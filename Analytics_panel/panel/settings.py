import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
ENV_FILE = ROOT.parent / ".env"
load_dotenv(ENV_FILE)

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql+psycopg2://localhost/analytics_panel")
MODSERVICE_URL = os.getenv("MODSERVICE_URL", "http://127.0.0.1:8000").rstrip("/")
LOGIN = os.getenv("PANEL_LOGIN", "admin")
PASSWORD_HASH = os.getenv("PANEL_PASSWORD_HASH", "")
HTTPS = os.getenv("PANEL_HTTPS", "false").lower() == "true"

SESSION_SECRET = os.getenv("PANEL_SESSION_SECRET", "")
