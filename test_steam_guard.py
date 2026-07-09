from steam.guard import SteamAuthenticator

def test_authenticator():
    sa = SteamAuthenticator({'shared_secret': 'TEST_SECRET_BASE64_STRING_123'})
    code = sa.get_code()
    print("Generated code:", code)

test_authenticator()
