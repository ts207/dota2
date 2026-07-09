import logging
import gevent
from steam.client import SteamClient
from dota2.client import Dota2Client

logging.basicConfig(format='[%(asctime)s] %(levelname)s %(name)s: %(message)s', level=logging.DEBUG)

client = SteamClient()
dota = Dota2Client(client)

@client.on('logged_on')
def start_dota():
    print("Logged into Steam!")
    dota.launch()

@dota.on('ready')
def fetch_stats():
    print("Dota 2 GC is ready!")
    print("Fetching top SourceTV games...")
    dota.request_top_source_tv_games()

@dota.on('top_source_tv_games')
def on_top_games(msg):
    print(f"Got {len(msg.game_list)} top games!")
    for g in msg.game_list:
        print(f"Match: {g.match_id} (delay: {g.delay})")
    
    print("Disconnecting...")
    client.disconnect()
    
client.anonymous_login()
client.run_forever()
