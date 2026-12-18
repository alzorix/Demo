import hashlib
import secrets
from getpass import getpass

from dotenv import set_key

from .settings import ENV_FILE, SESSION_SECRET


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 600_000)
    return salt.hex() + ":" + digest.hex()


def matches(password: str, saved: str) -> bool:
    try:
        salt = bytes.fromhex(saved.split(":")[0])
        return secrets.compare_digest(hash_password(password, salt), saved)
    except (ValueError, TypeError):
        return False


if __name__ == "__main__":
    password = getpass("Новый пароль администратора (от 8 симв): ")
    if not 8 <= len(password) <= 128 or not password.strip() or password != getpass("Повторите пароль: "):
        raise SystemExit("Нужен пароль от 8 до 128 символов или пароли не совпадают.")
    set_key(str(ENV_FILE), "PANEL_PASSWORD_HASH", hash_password(password))
    if len(SESSION_SECRET) < 32:
        set_key(str(ENV_FILE), "PANEL_SESSION_SECRET", secrets.token_hex(32))
    print("Настройки записаны в .env. Перезапустите панель.")
