import logging
from steam.client import SteamClient

logging.basicConfig(format='[%(asctime)s] %(levelname)s: %(message)s', level=logging.INFO)

print("=== Steam GC Interactive Setup ===")
print("This will log you in and save your session token locally.")
print("The background daemons will then be able to use this token without prompting for 2FA.")

client = SteamClient()

# This will prompt for username, password, and Steam Guard code via stdin
client.cli_login()

if client.logged_on:
    print("\n✅ Successfully logged in!")
    print("Your session token has been saved. The background bots can now log in automatically.")
    client.disconnect()
else:
    print("\n❌ Failed to log in.")
