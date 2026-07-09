import sys
import logging
import gevent
from steam.client import SteamClient
from steam.core.msg import MsgProto
from steam.enums.emsg import EMsg
from dota2.client import Dota2Client

logging.basicConfig(level=logging.WARNING)

username = sys.argv[1]
access_token = sys.argv[2]
lobby_id = int(sys.argv[3]) if len(sys.argv) > 3 else None

client = SteamClient()
dota = Dota2Client(client)

original_login = client.login
def custom_login(self, username, password='', login_key=None, auth_code=None, two_factor_code=None, login_id=None, access_token=None):
    if access_token:
        from steam.enums import EResult
        from steam.steamid import SteamID
        from steam.enums.common import EOSType
        import socket, struct
        
        def ip4_to_int(ip):
            return struct.unpack("!I", socket.inet_aton(ip))[0]
            
        eresult = self._pre_login()
        if eresult != EResult.OK:
            return eresult
            
        self.username = username
        message = MsgProto(EMsg.ClientLogon)
        message.header.steamid = SteamID(type='Individual', universe='Public')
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
    else:
        return original_login(username, password, login_key, auth_code, two_factor_code, login_id)

SteamClient.login = custom_login

@client.on('logged_on')
def start_dota():
    dota.launch()

@dota.on('ready')
def fetch_stats():
    if lobby_id:
        print(f"Requesting top source tv games for lobby {lobby_id}...")
        dota.request_top_source_tv_games(lobby_ids=[lobby_id])
    else:
        dota.request_top_source_tv_games()

@dota.on('top_source_tv_games')
def on_top_games(msg):
    if len(msg.game_list) > 0:
        for g in msg.game_list:
            print(f"Match ID: {g.match_id}, Lobby ID: {g.lobby_id}, League ID: {g.league_id}")
            print(f"Time: {g.game_time}, Lead: {g.radiant_lead}")
    else:
        print("No games found.")
    client.disconnect()

result = client.login(username, access_token=access_token)
if result == 1: # EResult.OK
    client.run_forever()
