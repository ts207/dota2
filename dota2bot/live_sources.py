"""Public live data sources used by the logger-only bot."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Generic, TypeVar

import aiohttp

from .side_features import decode_top_live_tower_state
from .receive_clock import capture_receive_time


log = logging.getLogger(__name__)
T = TypeVar("T")

CLOB_BOOK_URL = "https://clob.polymarket.com/book"
CLOB_MARKET_INFO_URL = "https://clob.polymarket.com/clob-markets/{condition_id}"
GAMMA_MARKETS_URL = "https://gamma-api.polymarket.com/markets"
TOP_LIVE_URL = "https://api.steampowered.com/IDOTA2Match_570/GetTopLiveGame/v1/"
MATCH_DETAILS_URL = "https://api.steampowered.com/IDOTA2Match_570/GetMatchDetails/v1/"
OPENDOTA_MATCH_URL = "https://api.opendota.com/api/matches/{match_id}"
GC_IPC_URL = os.environ.get("GC_IPC_URL", "http://127.0.0.1:22222/")


@dataclass
class GameSourceResult:
    """Outcome of a game-state fetch.

    A bare ``[]`` cannot distinguish "no matches are live" from "our API key was
    revoked". Callers need that distinction to decide whether to alarm, so the
    fetch reports how it went rather than only what it found.
    """

    games: list[dict[str, Any]] = field(default_factory=list)
    source: str = "none"
    ok: bool = False
    http_status: int | None = None
    error: str | None = None
    gc_connected: bool = False
    gc_last_response_age_sec: float | None = None

    def __len__(self) -> int:  # legacy call sites treat the result as a list
        return len(self.games)

    def __iter__(self):
        return iter(self.games)


@dataclass
class ExternalFetchResult(Generic[T]):
    """Typed result for sources where an empty payload is legitimate."""

    payload: T
    source: str
    ok: bool
    status: str
    http_status: int | None = None
    error: str | None = None
    latency_ms: float | None = None


def utc_from_ns(ns: int) -> str:
    return datetime.fromtimestamp(ns / 1_000_000_000, tz=timezone.utc).isoformat()


def utc_from_epoch_seconds(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, tz=timezone.utc).isoformat()


async def fetch_clob_book(
    session: aiohttp.ClientSession,
    token_id: str,
    timeout_ms: int = 2500,
) -> ExternalFetchResult[dict[str, Any] | None]:
    started = capture_receive_time()
    start_ns = started.wall_ns
    try:
        async with session.get(
            CLOB_BOOK_URL,
            params={"token_id": token_id},
            headers={"Accept-Encoding": "gzip, deflate"},
            timeout=aiohttp.ClientTimeout(total=timeout_ms / 1000.0),
        ) as resp:
            if resp.status != 200:
                return _fetch_result(
                    None,
                    source="polymarket_clob_rest",
                    ok=False,
                    status="http_error",
                    start_ns=start_ns,
                    http_status=resp.status,
                    error=f"http_{resp.status}",
                )
            try:
                data = await resp.json()
            except (json.JSONDecodeError, ValueError, TypeError) as exc:
                return _fetch_result(
                    None,
                    source="polymarket_clob_rest",
                    ok=False,
                    status="malformed_response",
                    start_ns=start_ns,
                    http_status=resp.status,
                    error=type(exc).__name__,
                )
    except asyncio.TimeoutError as exc:
        return _fetch_result(
            None,
            source="polymarket_clob_rest",
            ok=False,
            status="timeout",
            start_ns=start_ns,
            error=type(exc).__name__,
        )
    except (aiohttp.ClientError, OSError) as exc:
        return _fetch_result(
            None,
            source="polymarket_clob_rest",
            ok=False,
            status="transport_error",
            start_ns=start_ns,
            error=type(exc).__name__,
        )

    received = capture_receive_time()
    received_at_ns = received.wall_ns
    if not isinstance(data, dict):
        return _fetch_result(
            None,
            source="polymarket_clob_rest",
            ok=False,
            status="malformed_response",
            start_ns=start_ns,
            http_status=200,
            error="payload_not_object",
        )
    bids = _normalize_levels(data.get("bids") or [], reverse=True)
    asks = _normalize_levels(data.get("asks") or [], reverse=False)
    best_bid, bid_size = _best_bid(bids)
    best_ask, ask_size = _best_ask(asks)
    if best_bid is None and best_ask is None:
        return _fetch_result(
            None,
            source="polymarket_clob_rest",
            ok=False,
            status="empty_book",
            start_ns=start_ns,
            http_status=200,
            error="no_positive_levels",
        )
    spread = best_ask - best_bid if best_bid is not None and best_ask is not None else None
    mid = (best_bid + best_ask) / 2.0 if best_bid is not None and best_ask is not None else (best_ask or best_bid)
    book = {
        "book_event_id": f"B_{uuid.uuid4().hex[:12]}",
        "market_id": str(data.get("market") or ""),
        "asset_id": str(token_id),
        "received_at_utc": utc_from_ns(received_at_ns),
        "received_at_ns": received_at_ns,
        "received_monotonic_ns": received.monotonic_ns,
        "clock_boot_id": received.clock_id,
        "best_bid": best_bid,
        "best_ask": best_ask,
        "bid_size": bid_size,
        "ask_size": ask_size,
        "mid": mid,
        "spread": spread,
        "book_hash": data.get("hash"),
        "exchange_timestamp": data.get("timestamp"),
        "tick_size": _float_or_none(data.get("tick_size")),
        "min_order_size": _float_or_none(data.get("min_order_size")),
        "neg_risk": data.get("neg_risk"),
        "last_trade_price": _float_or_none(data.get("last_trade_price")),
        "bid_level_count": len(bids),
        "ask_level_count": len(asks),
        "bids_json": json.dumps(bids, separators=(",", ":"), sort_keys=True),
        "asks_json": json.dumps(asks, separators=(",", ":"), sort_keys=True),
        "request_start_ns": start_ns,
        "request_start_monotonic_ns": started.monotonic_ns,
        "refresh_latency_ns": received.monotonic_ns - started.monotonic_ns,
        "source": "polymarket_clob_rest",
    }
    return ExternalFetchResult(
        payload=book,
        source="polymarket_clob_rest",
        ok=True,
        status="ok",
        http_status=200,
        latency_ms=(received_at_ns - start_ns) / 1_000_000.0,
    )


async def fetch_clob_market_info(
    session: aiohttp.ClientSession,
    condition_id: str,
    timeout_ms: int = 2500,
) -> ExternalFetchResult[dict[str, Any] | None]:
    """Fetch and normalize CLOB V2 market constraints and fee parameters."""
    start_ns = time.time_ns()
    url = CLOB_MARKET_INFO_URL.format(condition_id=condition_id)
    try:
        async with session.get(
            url,
            headers={"Accept-Encoding": "gzip, deflate"},
            timeout=aiohttp.ClientTimeout(total=timeout_ms / 1000.0),
        ) as resp:
            if resp.status != 200:
                return _fetch_result(
                    None,
                    source="polymarket_clob_market_info",
                    ok=False,
                    status="http_error",
                    start_ns=start_ns,
                    http_status=resp.status,
                    error=f"http_{resp.status}",
                )
            try:
                data = await resp.json()
            except (json.JSONDecodeError, ValueError, TypeError) as exc:
                return _fetch_result(
                    None,
                    source="polymarket_clob_market_info",
                    ok=False,
                    status="malformed_response",
                    start_ns=start_ns,
                    http_status=resp.status,
                    error=type(exc).__name__,
                )
    except asyncio.TimeoutError as exc:
        return _fetch_result(
            None,
            source="polymarket_clob_market_info",
            ok=False,
            status="timeout",
            start_ns=start_ns,
            error=type(exc).__name__,
        )
    except (aiohttp.ClientError, OSError) as exc:
        return _fetch_result(
            None,
            source="polymarket_clob_market_info",
            ok=False,
            status="transport_error",
            start_ns=start_ns,
            error=type(exc).__name__,
        )

    if not isinstance(data, dict) or not isinstance(data.get("t"), list):
        return _fetch_result(
            None,
            source="polymarket_clob_market_info",
            ok=False,
            status="malformed_response",
            start_ns=start_ns,
            http_status=200,
            error="payload_missing_tokens",
        )
    received = capture_receive_time()
    received_at_ns = received.wall_ns
    fee = data.get("fd") if isinstance(data.get("fd"), dict) else {}
    normalized = {
        "condition_id": str(condition_id),
        "received_at_utc": utc_from_ns(received_at_ns),
        "received_at_ns": received_at_ns,
        "received_monotonic_ns": received.monotonic_ns,
        "clock_boot_id": received.clock_id,
        "minimum_order_size": _float_or_none(data.get("mos")),
        "minimum_tick_size": _float_or_none(data.get("mts")),
        "maker_base_fee_bps": _float_or_none(data.get("mbf")),
        "taker_base_fee_bps": _float_or_none(data.get("tbf")),
        "fee_rate": _float_or_none(fee.get("r")),
        "fee_exponent": _float_or_none(fee.get("e")),
        "taker_only": fee.get("to"),
        "rfq_enabled": data.get("rfqe"),
        "taker_order_delay_enabled": data.get("itode"),
        "blockaid_check_enabled": data.get("ibce"),
        "minimum_order_age_sec": _float_or_none(data.get("oas")),
        "game_start_time": data.get("gst"),
        "tokens": [
            {
                "token_id": str(token.get("t") or ""),
                "outcome": str(token.get("o") or ""),
            }
            for token in data["t"]
            if isinstance(token, dict) and token.get("t") not in (None, "")
        ],
        "raw_json": json.dumps(data, separators=(",", ":"), sort_keys=True),
        "source": "polymarket_clob_market_info",
    }
    return ExternalFetchResult(
        payload=normalized,
        source="polymarket_clob_market_info",
        ok=True,
        status="ok",
        http_status=200,
        latency_ms=(received_at_ns - start_ns) / 1_000_000.0,
    )


async def fetch_gc_games(session: aiohttp.ClientSession) -> GameSourceResult:
    """Read live game state from the local Game Coordinator daemon.

    The GC is the primary source: no API key, no rate limit, and its
    CSourceTVGameSmall entries carry team names and series_id, which the Steam
    Web API's GetTopLiveGame wrapper omits.
    """
    try:
        async with session.get(GC_IPC_URL, timeout=aiohttp.ClientTimeout(total=2.0)) as resp:
            if resp.status != 200:
                return GameSourceResult(
                    source="game_coordinator",
                    ok=False,
                    http_status=resp.status,
                    error=f"gc_ipc_http_{resp.status}",
                )
            payload = await resp.json()
    except (aiohttp.ClientError, asyncio.TimeoutError, OSError, json.JSONDecodeError) as exc:
        return GameSourceResult(
            source="game_coordinator",
            ok=False,
            error=f"gc_ipc_unreachable: {type(exc).__name__}",
        )

    received = capture_receive_time()
    meta = payload.get("meta") or {}
    games = [
        normalize_top_live_game(
            raw,
            received.wall_ns,
            received_monotonic_ns=received.monotonic_ns,
            clock_boot_id=received.clock_id,
        )
        for raw in (payload.get("games") or {}).values()
    ]
    return GameSourceResult(
        games=games,
        source="game_coordinator",
        ok=bool(meta.get("gc_connected")),
        http_status=200,
        error=None if meta.get("gc_connected") else "gc_not_connected",
        gc_connected=bool(meta.get("gc_connected")),
        gc_last_response_age_sec=meta.get("last_response_age_sec"),
    )


async def fetch_web_api_top_live_games(
    session: aiohttp.ClientSession,
    steam_api_key: str | None = None,
) -> GameSourceResult:
    """Legacy Steam Web API path, kept as opt-in corroboration only.

    A non-200 is reported rather than swallowed: a revoked key used to be
    indistinguishable from an empty game list, which let the bot run blind for
    four days.
    """
    key = steam_api_key or os.environ.get("STEAM_API_KEY")
    if not key:
        return GameSourceResult(source="steam_web_api", ok=False, error="missing_steam_api_key")

    out: dict[str, dict[str, Any]] = {}
    statuses: list[int] = []
    errors: list[str] = []

    async def fetch_partner(partner: int) -> None:
        try:
            async with session.get(
                TOP_LIVE_URL,
                params={"key": key, "partner": partner},
                timeout=aiohttp.ClientTimeout(total=6.0),
            ) as resp:
                statuses.append(resp.status)
                if resp.status != 200:
                    errors.append(f"http_{resp.status}")
                    return
                payload = await resp.json()
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, json.JSONDecodeError) as exc:
            errors.append(type(exc).__name__)
            return

        received = capture_receive_time()
        for raw in payload.get("game_list", []) or []:
            mid = str(raw.get("match_id") or "")
            if not mid:
                continue
            row = normalize_top_live_game(
                raw,
                received.wall_ns,
                received_monotonic_ns=received.monotonic_ns,
                clock_boot_id=received.clock_id,
            )
            # Partner 0 is canonical — always wins; others only fill gaps
            if partner == 0 or mid not in out:
                out[mid] = row

    await asyncio.gather(*(fetch_partner(p) for p in range(4)))

    ok = any(s == 200 for s in statuses)
    worst = next((s for s in statuses if s != 200), None)
    return GameSourceResult(
        games=list(out.values()),
        source="steam_web_api",
        ok=ok,
        http_status=worst if not ok else 200,
        error=None if ok else (errors[0] if errors else "no_response"),
    )


async def fetch_top_live_games(
    session: aiohttp.ClientSession,
    steam_api_key: str | None = None,
    *,
    allow_web_fallback: bool = False,
) -> GameSourceResult:
    """Fetch live game state, Game Coordinator first.

    The Web API fallback is off by default: it needs a key, returns strictly
    less, and its silent failure mode is what hid the outage.
    """
    result = await fetch_gc_games(session)
    if result.ok:
        return result

    if not allow_web_fallback:
        log.error("game coordinator unavailable (%s); no game state this cycle", result.error)
        return result

    log.warning("game coordinator unavailable (%s); falling back to Steam Web API", result.error)
    fallback = await fetch_web_api_top_live_games(session, steam_api_key=steam_api_key)
    fallback.gc_connected = False
    if not fallback.ok:
        log.error("steam web api also unavailable (%s)", fallback.error)
    return fallback


def gc_map_numbers(games: list[dict[str, Any]]) -> dict[str, int]:
    """Map numbers derived from the GC's series_id tracking.

    The Web API handed this over as ``radiant_series_wins + dire_series_wins +
    1``. The GC exposes ``series_id`` but not the win counts, so the daemon
    ranks a series' games by activate_time. That rank is only trustworthy when
    the daemon watched the series from its first game, so unconfident games are
    omitted here and fall through to the existing ``no_map_number`` reject.
    """
    out: dict[str, int] = {}
    for game in games:
        match_id = str(game.get("match_id") or "")
        number = game.get("game_number")
        if match_id and number and game.get("game_number_confident"):
            out[match_id] = int(number)
    return out


async def fetch_live_league_map_numbers(session: aiohttp.ClientSession, steam_api_key: str | None = None) -> dict[str, int]:
    key = steam_api_key or os.environ.get("STEAM_API_KEY")
    if not key:
        return {}
    
    url = "https://api.steampowered.com/IDOTA2Match_570/GetLiveLeagueGames/v1/"
    try:
        async with session.get(
            url,
            params={"key": key},
            timeout=aiohttp.ClientTimeout(total=6.0),
        ) as resp:
            if resp.status != 200:
                return {}
            payload = await resp.json()
    except (aiohttp.ClientError, asyncio.TimeoutError, OSError, json.JSONDecodeError):
        return {}
        
    out = {}
    for raw in payload.get("result", {}).get("games", []):
        match_id = str(raw.get("match_id") or "")
        if match_id:
            r_wins = int(raw.get("radiant_series_wins") or 0)
            d_wins = int(raw.get("dire_series_wins") or 0)
            out[match_id] = r_wins + d_wins + 1
    return out


async def fetch_match_outcome(
    session: aiohttp.ClientSession,
    match_id: str,
    steam_api_key: str | None = None,
) -> dict[str, Any]:
    """Fetch final radiant_win for a completed match.

    Returns status=pending when neither source has a final winner yet.
    """
    steam = await fetch_steam_match_outcome(session, match_id, steam_api_key=steam_api_key)
    if steam.get("status") == "settled":
        return steam
    opendota = await fetch_opendota_match_outcome(session, match_id)
    if opendota.get("status") == "settled":
        return opendota
    return {
        "match_id": str(match_id),
        "radiant_win": None,
        "outcome_source": None,
        "status": "pending",
        "error": steam.get("error") or opendota.get("error"),
    }


async def fetch_steam_match_outcome(
    session: aiohttp.ClientSession,
    match_id: str,
    steam_api_key: str | None = None,
) -> dict[str, Any]:
    key = steam_api_key or os.environ.get("STEAM_API_KEY")
    if not key:
        return {"match_id": str(match_id), "radiant_win": None, "outcome_source": "steam_match_details", "status": "missing_key"}
    try:
        async with session.get(
            MATCH_DETAILS_URL,
            params={"key": key, "match_id": match_id},
            timeout=aiohttp.ClientTimeout(total=8.0),
        ) as resp:
            if resp.status != 200:
                return {
                    "match_id": str(match_id),
                    "radiant_win": None,
                    "outcome_source": "steam_match_details",
                    "status": "pending",
                    "error": f"http_{resp.status}",
                }
            payload = await resp.json()
    except (aiohttp.ClientError, asyncio.TimeoutError, OSError, json.JSONDecodeError) as exc:
        return {
            "match_id": str(match_id),
            "radiant_win": None,
            "outcome_source": "steam_match_details",
            "status": "pending",
            "error": type(exc).__name__,
        }

    result = payload.get("result") or {}
    if isinstance(result.get("radiant_win"), bool):
        return {
            "match_id": str(match_id),
            "radiant_win": bool(result["radiant_win"]),
            "outcome_source": "steam_match_details",
            "status": "settled",
            "error": None,
        }
    return {
        "match_id": str(match_id),
        "radiant_win": None,
        "outcome_source": "steam_match_details",
        "status": "pending",
        "error": str(result.get("error") or ""),
    }


async def fetch_opendota_match_outcome(session: aiohttp.ClientSession, match_id: str) -> dict[str, Any]:
    try:
        async with session.get(
            OPENDOTA_MATCH_URL.format(match_id=match_id),
            timeout=aiohttp.ClientTimeout(total=8.0),
        ) as resp:
            if resp.status != 200:
                return {
                    "match_id": str(match_id),
                    "radiant_win": None,
                    "outcome_source": "opendota",
                    "status": "pending",
                    "error": f"http_{resp.status}",
                }
            payload = await resp.json()
    except (aiohttp.ClientError, asyncio.TimeoutError, OSError, json.JSONDecodeError) as exc:
        return {
            "match_id": str(match_id),
            "radiant_win": None,
            "outcome_source": "opendota",
            "status": "pending",
            "error": type(exc).__name__,
        }
    if isinstance(payload.get("radiant_win"), bool):
        return {
            "match_id": str(match_id),
            "radiant_win": bool(payload["radiant_win"]),
            "outcome_source": "opendota",
            "status": "settled",
            "error": None,
        }
    return {
        "match_id": str(match_id),
        "radiant_win": None,
        "outcome_source": "opendota",
        "status": "pending",
        "error": "",
    }


async def fetch_active_gamma_markets(
    session: aiohttp.ClientSession,
    limit: int = 1000,
) -> ExternalFetchResult[list[dict[str, Any]]]:
    start_ns = time.time_ns()
    urls_params = [
        {"active": "true", "closed": "false", "limit": str(limit)},
        {"active": "true", "closed": "false", "limit": str(limit), "series_slug": "dota-2"},
    ]
    seen_event_ids: set[str] = set()
    events: list[dict[str, Any]] = []
    statuses: list[int] = []
    errors: list[str] = []
    for params in urls_params:
        try:
            async with session.get(
                "https://gamma-api.polymarket.com/events",
                params=params,
                headers={"Accept-Encoding": "gzip, deflate"},
                timeout=aiohttp.ClientTimeout(total=10.0),
            ) as resp:
                statuses.append(resp.status)
                if resp.status == 200:
                    try:
                        resp_json = await resp.json()
                    except (json.JSONDecodeError, ValueError, TypeError) as exc:
                        errors.append(f"malformed_response:{type(exc).__name__}")
                        continue
                    if isinstance(resp_json, list):
                        for ev in resp_json:
                            eid = str(ev.get("id") or "")
                            if eid and eid not in seen_event_ids:
                                seen_event_ids.add(eid)
                                events.append(ev)
                    else:
                        errors.append("malformed_response:payload_not_list")
                else:
                    errors.append(f"http_{resp.status}")
        except asyncio.TimeoutError as exc:
            errors.append(f"timeout:{type(exc).__name__}")
        except (aiohttp.ClientError, OSError) as exc:
            errors.append(f"transport_error:{type(exc).__name__}")

    out = []
    for event in events:
        teams_text = " ".join(t.get("name", "") for t in event.get("teams", []))
        for market in event.get("markets", []):
            if isinstance(market, dict):
                market["groupItemTitle"] = str(market.get("groupItemTitle") or "") + " " + teams_text
                market["events"] = [event]
                out.append(market)
    ok = any(status == 200 for status in statuses) and not (
        not events and errors and all(error.startswith("malformed_response") for error in errors)
    )
    if ok:
        status = "ok"
        error = None
    elif errors:
        status = errors[0].split(":", 1)[0]
        error = errors[0]
    else:
        status = "no_response"
        error = "no_response"
    return _fetch_result(
        out,
        source="polymarket_gamma",
        ok=ok,
        status=status,
        start_ns=start_ns,
        http_status=200 if ok else next((code for code in statuses if code != 200), None),
        error=error,
    )


def _fetch_result(
    payload: T,
    *,
    source: str,
    ok: bool,
    status: str,
    start_ns: int,
    http_status: int | None = None,
    error: str | None = None,
) -> ExternalFetchResult[T]:
    return ExternalFetchResult(
        payload=payload,
        source=source,
        ok=ok,
        status=status,
        http_status=http_status,
        error=error,
        latency_ms=(time.time_ns() - start_ns) / 1_000_000.0,
    )


def filter_dota_gamma_markets(markets: list[dict[str, Any]]) -> list[dict[str, Any]]:
    keywords = ["dota", "dota 2", "dreamleague", "the international", "esl one", "blast slam"]
    out = []
    for market in markets:
        text = " ".join(
            str(market.get(k) or "")
            for k in ["question", "title", "slug", "description", "groupItemTitle"]
        ).lower()
        events = market.get("events") or []
        if isinstance(events, list):
            text += " " + " ".join(str(e.get(k) or "") for e in events for k in ["title", "slug", "description"]).lower()
        if any(keyword in text for keyword in keywords):
            out.append(market)
    return out


def gamma_market_token_rows(markets: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for market in markets:
        token_ids = _json_list(market.get("clobTokenIds"))
        outcomes = _json_list(market.get("outcomes"))
        if len(token_ids) < 2:
            continue
        yes_team = str(outcomes[0]) if len(outcomes) >= 1 else "Yes"
        no_team = str(outcomes[1]) if len(outcomes) >= 2 else "No"
        for idx, token_id in enumerate(token_ids[:2]):
            outcome = str(outcomes[idx]) if idx < len(outcomes) else ("Yes" if idx == 0 else "No")
            opposing_id = str(token_ids[1] if idx == 0 else token_ids[0]) if len(token_ids) >= 2 else ""
            yes_token_id = str(token_ids[0]) if len(token_ids) >= 1 else ""
            no_token_id = str(token_ids[1]) if len(token_ids) >= 2 else ""
            
            rows.append(
                {
                    "market_id": str(market.get("id") or ""),
                    "condition_id": str(market.get("conditionId") or ""),
                    "market_name": str(market.get("question") or market.get("title") or market.get("slug") or ""),
                    "market_type": str(market.get("sportsMarketType") or ""),
                    "token_id": str(token_id),
                    "opposing_token_id": opposing_id,
                    "yes_token_id": yes_token_id,
                    "no_token_id": no_token_id,
                    "yes_team": yes_team,
                    "no_team": no_team,
                    "side": outcome.upper(),
                    "active": bool(market.get("active")),
                    "closed": bool(market.get("closed")),
                    "accepting_orders": bool(market.get("acceptingOrders")),
                    "best_bid_hint": market.get("bestBid"),
                    "best_ask_hint": market.get("bestAsk"),
                    "source": "polymarket_gamma",
                }
            )
    return rows


def normalize_top_live_game(
    raw: dict[str, Any],
    received_at_ns: int,
    *,
    received_monotonic_ns: int | None = None,
    clock_boot_id: str | None = None,
) -> dict[str, Any]:
    radiant_lead = _int_or_none(raw.get("radiant_lead"))
    source_last_update = _float_or_none(raw.get("last_update_time"))
    source_update_age_sec = None
    source_clock_skew_sec = None
    source_last_update_utc = None
    if source_last_update is not None:
        signed_age_sec = received_at_ns / 1_000_000_000.0 - source_last_update
        source_update_age_sec = max(signed_age_sec, 0.0)
        source_clock_skew_sec = max(-signed_age_sec, 0.0)
        source_last_update_utc = utc_from_epoch_seconds(source_last_update)
    broadcast_delay_s = _int_or_none(raw.get("delay"))
    deactivate_time = _float_or_none(raw.get("deactivate_time"))
    received_at_sec = received_at_ns / 1_000_000_000.0
    building_state = _int_or_none(raw.get("building_state"))
    if building_state == 0:
        building_state = None  # proto3 default for an unset field; see decode_top_live_tower_state
    return {
        "received_at_utc": utc_from_ns(received_at_ns),
        "received_at_ns": received_at_ns,
        "received_monotonic_ns": received_monotonic_ns,
        "clock_boot_id": clock_boot_id,
        "match_id": str(raw.get("match_id") or raw.get("lobby_id") or ""),
        "lobby_id": str(raw.get("lobby_id") or ""),
        "league_id": str(raw.get("league_id") or ""),
        "series_id": str(raw.get("series_id") or ""),
        "server_steam_id": str(raw.get("server_steam_id") or ""),
        "game_time_sec": _int_or_none(raw.get("game_time")),
        "radiant_lead": radiant_lead,
        "radiant_score": _int_or_none(raw.get("radiant_score")),
        "dire_score": _int_or_none(raw.get("dire_score")),
        "building_state": building_state,
        # Neither source exposes tower_state directly; it is recoverable from
        # building_state and reproduces the real mask exactly (validated at
        # 100% on every backtest row carrying both fields). Leaving this None
        # silently zeroed side_tower/structure_score for the live model.
        "tower_state": decode_top_live_tower_state(building_state),
        "stream_delay_s": broadcast_delay_s,
        "broadcast_delay_s": broadcast_delay_s,
        "source_last_update_utc": source_last_update_utc,
        "source_update_age_sec": source_update_age_sec,
        "source_clock_skew_sec": source_clock_skew_sec,
        "data_source": raw.get("data_source") or "steam_top_live",
        "spectators": _int_or_none(raw.get("spectators")),
        "game_over": bool(deactivate_time and deactivate_time <= received_at_sec),
        "radiant_team": raw.get("team_name_radiant"),
        "dire_team": raw.get("team_name_dire"),
        "radiant_team_id": str(raw.get("team_id_radiant") or ""),
        "dire_team_id": str(raw.get("team_id_dire") or ""),
        "game_number": _int_or_none(raw.get("game_number")),
        "game_number_confident": bool(raw.get("game_number_confident")),
        "radiant_net_worth": None,
        "dire_net_worth": None,
        "net_worth_diff": radiant_lead,
        "state_hash": _state_hash(raw),
        "state_changed": None,
        "seconds_since_state_change": None,
        "raw_json": json.dumps(raw, separators=(",", ":"), sort_keys=True),
    }


def _best_bid(levels: list[dict[str, Any]]) -> tuple[float | None, float | None]:
    parsed = _parse_levels(levels)
    return max(parsed, key=lambda x: x[0]) if parsed else (None, None)


def _best_ask(levels: list[dict[str, Any]]) -> tuple[float | None, float | None]:
    parsed = _parse_levels(levels)
    return min(parsed, key=lambda x: x[0]) if parsed else (None, None)


def _parse_levels(levels: list[dict[str, Any]]) -> list[tuple[float, float]]:
    parsed: list[tuple[float, float]] = []
    for level in levels:
        try:
            price = float(level["price"])
            size = float(level.get("size") or 0.0)
        except (TypeError, ValueError, KeyError):
            continue
        if size > 0:
            parsed.append((price, size))
    return parsed


def _normalize_levels(
    levels: list[dict[str, Any]],
    *,
    reverse: bool,
) -> list[dict[str, float]]:
    normalized = [
        {"price": price, "size": size}
        for price, size in _parse_levels(levels)
    ]
    return sorted(normalized, key=lambda level: level["price"], reverse=reverse)


def _int_or_none(value: Any) -> int | None:
    try:
        if value in (None, ""):
            return None
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _float_or_none(value: Any) -> float | None:
    try:
        if value in (None, ""):
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _state_hash(raw: dict[str, Any]) -> str:
    state = {
        key: raw.get(key)
        for key in [
            "match_id",
            "game_time",
            "radiant_lead",
            "radiant_score",
            "dire_score",
            "building_state",
            "deactivate_time",
        ]
    }
    encoded = json.dumps(state, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha1(encoded).hexdigest()


def _json_list(value: Any) -> list[Any]:
    if isinstance(value, list):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return []
        return parsed if isinstance(parsed, list) else []
    return []
