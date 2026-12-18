import os
import secrets

os.environ["PANEL_SESSION_SECRET"] = secrets.token_hex(32)
