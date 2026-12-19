import base64
import hashlib
import hmac
import json
import time
from urllib.parse import parse_qsl

from cryptography.fernet import Fernet, InvalidToken

from app.config import get_settings


def _fernet() -> Fernet:
    settings = get_settings()
    secret = settings.token_encryption_key
    if not secret:
        if settings.dev_mode:
            secret = "dev-only-insecure-token-encryption-key"
        else:
            raise RuntimeError("TOKEN_ENCRYPTION_KEY is not set")
    key = base64.urlsafe_b64encode(hashlib.sha256(secret.encode("utf-8")).digest())
    return Fernet(key)


def encrypt_text(value: str) -> str:
    return _fernet().encrypt(value.encode("utf-8")).decode("ascii")


def decrypt_text(value: str | None) -> str:
    if not value:
        raise ValueError("Empty encrypted value")
    try:
        return _fernet().decrypt(value.encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise ValueError("Cannot decrypt token. Check TOKEN_ENCRYPTION_KEY.") from exc


def token_hash(token: str) -> str:
    return hashlib.sha256(token.strip().encode("utf-8")).hexdigest()


def validate_init_data(
    init_data: str,
    bot_token: str,
    max_age: int = 86400,
    now_ts: int | None = None,
) -> dict:
    """Validate Telegram WebApp initData and return the Telegram user object."""
    if not init_data or not bot_token:
        raise ValueError("initData yoki bot token yo'q")
    pairs = dict(parse_qsl(init_data, keep_blank_values=True, strict_parsing=False))
    received_hash = pairs.pop("hash", "")
    if not received_hash:
        raise ValueError("initData hash yo'q")
    check_string = "\n".join(f"{key}={pairs[key]}" for key in sorted(pairs))
    secret_key = hmac.new(b"WebAppData", bot_token.encode("utf-8"), hashlib.sha256).digest()
    calculated = hmac.new(secret_key, check_string.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(calculated, received_hash):
        raise ValueError("initData imzosi noto'g'ri")
    try:
        auth_date = int(pairs.get("auth_date", "0"))
    except ValueError as exc:
        raise ValueError("auth_date noto'g'ri") from exc
    current = int(time.time()) if now_ts is None else now_ts
    if auth_date <= 0 or current - auth_date > max_age:
        raise ValueError("initData muddati tugagan")
    if auth_date > current + 300:
        raise ValueError("auth_date kelajakda")
    try:
        user = json.loads(pairs.get("user", "{}"))
    except json.JSONDecodeError as exc:
        raise ValueError("initData user noto'g'ri") from exc
    if not isinstance(user, dict) or not user.get("id"):
        raise ValueError("initData foydalanuvchisi yo'q")
    return user


def sign_init_data(fields: dict, bot_token: str) -> str:
    """Helper used by tests to create valid Telegram initData."""
    pairs = {k: str(v) for k, v in fields.items() if v is not None}
    check_string = "\n".join(f"{key}={pairs[key]}" for key in sorted(pairs))
    secret_key = hmac.new(b"WebAppData", bot_token.encode("utf-8"), hashlib.sha256).digest()
    pairs["hash"] = hmac.new(secret_key, check_string.encode("utf-8"), hashlib.sha256).hexdigest()
    from urllib.parse import urlencode
    return urlencode(pairs)
