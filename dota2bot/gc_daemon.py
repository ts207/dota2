"""Dota 2 Game Coordinator daemon.

Primary live game-state source. Replaces the Steam Web API GetTopLiveGame /
GetLiveLeagueGames path, which requires an API key and returns a strict subset
of what the GC exposes.

The GC message ``CMsgClientToGCFindTopSourceTVGames`` answers with
``CSourceTVGameSmall`` entries carrying team names, ``league_id`` and
``series_id`` -- none of which the Web API's GetTopLiveGame wrapper exposes.

Serves the collected state over a local IPC endpoint on 127.0.0.1:22222 as:

    {"meta": {...}, "games": {"<match_id>": {...}, ...}}

``meta`` always reports GC connectivity and the age of the newest observation,
so a stalled daemon reads as stale rather than as "no games live".
"""

from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path

import gevent
from gevent.pywsgi import WSGIServer
from steam.client import SteamClient
from steam.core.msg import MsgProto
from steam.enums.emsg import EMsg
from dota2.client import Dota2Client
from dota2.enums import EDOTAGCMsg


logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
log = logging.getLogger("gc_daemon")

IPC_HOST = "127.0.0.1"
IPC_PORT = 22222

# GC returns 10 games per request; page to cover the top 100.
PAGE_STARTS = tuple(range(0, 100, 10))
POLL_INTERVAL_SEC = 5.0
PAGE_SLEEP_SEC = 0.4
MAX_LEAGUE_IDS = 20
INCLUDE_ANONYMOUS_TOP_GAMES = os.environ.get("GC_INCLUDE_ANONYMOUS_TOP_GAMES", "").lower() in {"1", "true", "yes"}

# Drop games we have not seen an update for in this long.
GAME_TTL_SEC = 300.0

# A game first observed at or below this game_time was seen near its start, so
# the series it belongs to can be numbered with confidence.
SERIES_START_GRACE_SEC = 300

SERIES_STATE_PATH = Path(os.environ.get("GC_SERIES_STATE", "logs/gc_series_state.json"))


def _require_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise SystemExit(
            f"{name} is not set. Copy .env.example to .env and fill it in; "
            f"never hardcode Steam credentials in source."
        )
    return value


def _load_env_file(path: Path) -> None:
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


class SeriesTracker:
    """Derives a game's number within its series from GC ``series_id``.

    The Web API gave this away for free as ``radiant_series_wins +
    dire_series_wins + 1``. The GC exposes ``series_id`` but not the win
    counts, so we rank the games we have observed for a series by
    ``activate_time``.

    That ranking is only trustworthy when we watched the series from its first
    game. If the daemon started mid-series, the earliest game we know about is
    not necessarily game 1, so the rank is reported but flagged unconfident and
    the consumer rejects it (``no_map_number``) exactly as before.
    """

    def __init__(self, path: Path = SERIES_STATE_PATH) -> None:
        self.path = path
        # series_id -> {match_id: {"activate_time": int, "seen_at_game_time": int}}
        self.series: dict[str, dict[str, dict[str, int]]] = {}
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            self.series = json.loads(self.path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            log.warning("could not load series state (%s); starting empty", exc)
            self.series = {}

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self.series), encoding="utf-8")
        tmp.rename(self.path)

    def observe(self, series_id: int, match_id: str, activate_time: int, game_time: int) -> None:
        if not series_id or not match_id:
            return
        games = self.series.setdefault(str(series_id), {})
        if match_id not in games:
            games[match_id] = {
                "activate_time": int(activate_time or 0),
                "seen_at_game_time": int(game_time or 0),
            }

    def game_number(self, series_id: int, match_id: str) -> tuple[int | None, bool]:
        """Return (game_number, confident)."""
        if not series_id or not match_id:
            return None, False
        games = self.series.get(str(series_id)) or {}
        if match_id not in games:
            return None, False
        ordered = sorted(games.items(), key=lambda kv: kv[1]["activate_time"])
        rank = [mid for mid, _ in ordered].index(match_id) + 1
        earliest_seen_at = ordered[0][1]["seen_at_game_time"]
        confident = earliest_seen_at <= SERIES_START_GRACE_SEC
        return rank, confident


class GCState:
    def __init__(self) -> None:
        self.games: dict[str, dict] = {}
        self.connected = False
        self.last_response_at: float | None = None
        self.active_league_ids: set[int] = set()
        self.match_metadata: dict[str, dict] = {}
        self.series = SeriesTracker()

    def expire(self) -> None:
        cutoff = time.time() - GAME_TTL_SEC
        stale = [mid for mid, g in self.games.items() if g["observed_at"] < cutoff]
        for mid in stale:
            del self.games[mid]

    def snapshot(self) -> dict:
        now = time.time()
        age = None if self.last_response_at is None else round(now - self.last_response_at, 3)
        return {
            "meta": {
                "gc_connected": self.connected,
                "generated_at": now,
                "last_response_age_sec": age,
                "game_count": len(self.games),
                "active_league_ids": sorted(self.active_league_ids),
                "match_metadata_count": len(self.match_metadata),
            },
            "games": self.games,
        }


state = GCState()


def normalize_source_tv_game(g, observed_at: float, series: SeriesTracker, match_metadata: dict[str, dict]) -> dict | None:
    """Flatten a CSourceTVGameSmall into a plain dict.

    Keys deliberately mirror the protobuf field names, which are also the field
    names the Steam Web API's GetTopLiveGame wrapper returns. That lets
    ``live_sources.normalize_top_live_game`` consume GC and Web API payloads
    through one code path instead of two.

    Extras beyond the Web API shape: ``series_id``, ``game_number``,
    ``game_number_confident``.
    """
    match_id = str(getattr(g, "match_id", 0) or getattr(g, "lobby_id", 0) or "")
    if not match_id or match_id == "0":
        return None

    activate_time = int(getattr(g, "activate_time", 0) or 0)
    game_time = int(getattr(g, "game_time", 0) or 0)
    series_id = int(getattr(g, "series_id", 0) or 0)
    metadata = match_metadata.get(match_id) or {}
    league_id = int(getattr(g, "league_id", 0) or 0)
    if not league_id:
        league_id = int(metadata.get("league_id") or 0)
    team_name_radiant = getattr(g, "team_name_radiant", "") or metadata.get("team_name_radiant") or None
    team_name_dire = getattr(g, "team_name_dire", "") or metadata.get("team_name_dire") or None
    team_id_radiant = int(getattr(g, "team_id_radiant", 0) or metadata.get("team_id_radiant") or 0)
    team_id_dire = int(getattr(g, "team_id_dire", 0) or metadata.get("team_id_dire") or 0)

    if not INCLUDE_ANONYMOUS_TOP_GAMES and not (league_id and team_name_radiant and team_name_dire):
        return None

    series.observe(series_id, match_id, activate_time, game_time)
    game_number, game_number_confident = series.game_number(series_id, match_id)
    if not game_number and metadata.get("game_number"):
        game_number = int(metadata["game_number"])
        game_number_confident = True

    return {
        "match_id": match_id,
        "lobby_id": int(getattr(g, "lobby_id", 0) or 0),
        "league_id": league_id,
        "series_id": series_id,
        "server_steam_id": int(getattr(g, "server_steam_id", 0) or 0),
        "team_name_radiant": team_name_radiant,
        "team_name_dire": team_name_dire,
        "team_id_radiant": team_id_radiant,
        "team_id_dire": team_id_dire,
        "game_time": game_time,
        "radiant_lead": getattr(g, "radiant_lead", None),
        "radiant_score": getattr(g, "radiant_score", None),
        "dire_score": getattr(g, "dire_score", None),
        "building_state": getattr(g, "building_state", None),
        "delay": getattr(g, "delay", None),
        "spectators": getattr(g, "spectators", None),
        "activate_time": activate_time,
        "deactivate_time": int(getattr(g, "deactivate_time", 0) or 0),
        # GC reports last_update_time as a unix timestamp. Preserve it:
        # overwriting it with wall-clock now() destroys the source-staleness
        # signal the kill-momentum rules gate on via max_source_update_age_sec.
        "last_update_time": getattr(g, "last_update_time", None),
        "game_number": game_number,
        "game_number_confident": bool(game_number_confident),
        "data_source": "game_coordinator",
        "observed_at": observed_at,
    }


def build_client() -> tuple[SteamClient, Dota2Client]:
    client = SteamClient()
    dota = Dota2Client(client)
    _install_access_token_login(client)
    return client, dota


def _install_access_token_login(client: SteamClient) -> None:
    """Teach SteamClient.login to accept a refresh token.

    The upstream client predates Steam's JWT refresh tokens and only knows
    password / login_key flows.
    """
    original_login = client.login

    def custom_login(
        self,
        username,
        password="",
        login_key=None,
        auth_code=None,
        two_factor_code=None,
        login_id=None,
        access_token=None,
    ):
        if not access_token:
            return original_login(username, password, login_key, auth_code, two_factor_code, login_id)

        import socket
        import struct

        from steam.enums import EResult
        from steam.enums.common import EOSType
        from steam.steamid import SteamID

        def ip4_to_int(ip):
            return struct.unpack("!I", socket.inet_aton(ip))[0]

        eresult = self._pre_login()
        if eresult != EResult.OK:
            return eresult
        self.username = username
        message = MsgProto(EMsg.ClientLogon)
        message.header.steamid = SteamID(type="Individual", universe="Public")
        message.body.protocol_version = 65580
        message.body.client_package_version = 1561159470
        message.body.client_os_type = EOSType.Windows10
        message.body.client_language = "english"
        message.body.should_remember_password = True
        message.body.supports_rate_limit_response = True
        message.body.chat_mode = self.chat_mode
        message.body.obfuscated_private_ip.v4 = ip4_to_int(self.connection.local_address) ^ 0xF00DBAAD
        message.body.account_name = username
        message.body.access_token = access_token
        self.send(message)
        resp = self.wait_msg(EMsg.ClientLogOnResponse, timeout=30)
        if resp and resp.body.eresult == EResult.OK:
            self.sleep(0.5)
        return EResult(resp.body.eresult) if resp else EResult.Fail

    SteamClient.login = custom_login


def poll_gc(dota: Dota2Client) -> None:
    while True:
        if not dota.ready:
            gevent.sleep(POLL_INTERVAL_SEC)
            continue
        try:
            dota.send(EDOTAGCMsg.EMsgClientToGCTopLeagueMatchesRequest, {})
            gevent.sleep(PAGE_SLEEP_SEC)

            # Unfiltered SourceTV carries the live state. It often omits team
            # names and league ids, so normalize_source_tv_game only publishes
            # rows whose match_id can be overlaid from TopLeagueMatches.
            for start in PAGE_STARTS:
                dota.request_top_source_tv_games(start_game=start)
                gevent.sleep(PAGE_SLEEP_SEC)

            league_ids = sorted(state.active_league_ids)[:MAX_LEAGUE_IDS]
            if league_ids:
                for league_id in league_ids:
                    for start in PAGE_STARTS:
                        dota.request_top_source_tv_games(league_id=league_id, start_game=start)
                        gevent.sleep(PAGE_SLEEP_SEC)
        except Exception as exc:  # noqa: BLE001 - keep the daemon alive across GC hiccups
            log.error("request_top_source_tv_games failed: %s", exc)
        state.expire()
        try:
            state.series.save()
        except OSError as exc:
            log.warning("could not persist series state: %s", exc)
        gevent.sleep(POLL_INTERVAL_SEC)


def application(environ, start_response):
    if environ["PATH_INFO"] != "/":
        start_response("404 Not Found", [("Content-Type", "text/plain")])
        return [b"Not Found"]
    payload = json.dumps(state.snapshot()).encode("utf-8")
    start_response("200 OK", [("Content-Type", "application/json")])
    return [payload]


def run_http_server() -> None:
    log.info("local IPC server on %s:%s", IPC_HOST, IPC_PORT)
    WSGIServer((IPC_HOST, IPC_PORT), application, log=None).serve_forever()


def main() -> None:
    _load_env_file(Path(".env"))
    username = _require_env("STEAM_USERNAME")
    refresh_token = _require_env("STEAM_REFRESH_TOKEN")

    client, dota = build_client()

    @client.on("logged_on")
    def _on_logged_on():
        log.info("logged into Steam; launching Dota 2 GC")
        state.connected = False
        dota.launch()

    @client.on("disconnected")
    def _on_disconnected():
        log.error("disconnected from Steam")
        state.connected = False

    @dota.on("ready")
    def _on_ready():
        log.info("GC ready; starting poller")
        state.connected = True
        gevent.spawn(poll_gc, dota)

    @dota.on("notready")
    def _on_notready():
        log.error("GC went not-ready")
        state.connected = False

    @dota.on("top_source_tv_games")
    def _on_top_games(msg):
        observed_at = time.time()
        state.last_response_at = observed_at
        for raw in msg.game_list:
            game = normalize_source_tv_game(raw, observed_at, state.series, state.match_metadata)
            if game:
                state.games[game["match_id"]] = game

    @dota.on(EDOTAGCMsg.EMsgGCToClientTopLeagueMatchesResponse)
    def _on_top_league_matches(msg):
        league_ids: set[int] = set()
        metadata: dict[str, dict] = {}
        for match in msg.matches:
            match_id = str(getattr(match, "match_id", 0) or "")
            tourney = getattr(match, "tourney", None)
            league_id = int(getattr(tourney, "league_id", 0) or 0)
            if league_id:
                league_ids.add(league_id)
            if match_id and match_id != "0":
                metadata[match_id] = {
                    "league_id": league_id,
                    "game_number": int(getattr(tourney, "series_game", 0) or 0),
                    "series_type": int(getattr(tourney, "series_type", 0) or 0),
                    "team_name_radiant": getattr(tourney, "radiant_team_name", "") or None,
                    "team_name_dire": getattr(tourney, "dire_team_name", "") or None,
                    "team_id_radiant": int(getattr(tourney, "radiant_team_id", 0) or 0),
                    "team_id_dire": int(getattr(tourney, "dire_team_id", 0) or 0),
                }
        if league_ids:
            state.active_league_ids = league_ids
        if metadata:
            state.match_metadata = metadata
            log.info(
                "tracking %s active league ids and %s match metadata rows from GC top league matches",
                len(league_ids),
                len(metadata),
            )

    gevent.spawn(run_http_server)
    log.info("connecting to Steam as %s", username)
    client.login(username, access_token=refresh_token)
    client.run_forever()


if __name__ == "__main__":
    main()
