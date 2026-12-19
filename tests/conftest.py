"""Test muhiti: SQLite baza, tashqi tarmoq chaqiruvlari mock qilinadi."""
import hashlib
import os
import pathlib
import re
import sys
from unittest.mock import AsyncMock

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

TEST_DB = ROOT / "test_suite.db"
for suffix in ("", "-wal", "-shm", "-journal"):
    p = pathlib.Path(str(TEST_DB) + suffix)
    if p.exists():
        p.unlink()

os.environ.update({
    "DATABASE_URL": f"sqlite+aiosqlite:///{TEST_DB}",
    "DEV_MODE": "true",
    "DISABLE_BOTS": "true",
    "ADMIN_ID": "777",
    "TOKEN_ENCRYPTION_KEY": "unit-test-secret-key",
    "WEBAPP_URL": "http://testserver",
    "BOT_TOKEN": "123456:AAmakerFakeTokenAAAAAAAAAAAAAAAAAAAA",
    "AI_API_KEY": "",
    "AI_MODEL": "gpt-4o-mini",
    "SMM_API_URL": "",
    "SMM_API_KEY": "",
    "LOG_LEVEL": "WARNING",
})

import httpx  # noqa: E402
import pytest_asyncio  # noqa: E402
from aiogram import Bot  # noqa: E402

from app.database import SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Base  # noqa: E402
from app.services import bot_factory  # noqa: E402
from app.services.common import ensure_bot_types  # noqa: E402

FAKE_INVOICE = "https://t.me/$test_invoice_link"


async def _fake_validate_token(token: str) -> dict:
    token = (token or "").strip()
    if not re.match(r"^\d{6,12}:[A-Za-z0-9_-]{30,}$", token):
        raise bot_factory.BotCreationError("Token formati noto'g'ri.")
    uniq = token.split(":", 1)[1].split("_", 1)[0].lower()
    return {
        "id": int(hashlib.sha1(token.encode()).hexdigest()[:8], 16),
        "username": f"{uniq}_bot",
        "first_name": "Test Bot",
        "token": token,
    }


async def _fake_invoice(*args, **kwargs) -> str:
    return FAKE_INVOICE


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def client():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with SessionLocal() as session:
        await ensure_bot_types(session)
        await session.commit()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c
    await engine.dispose()


@pytest_asyncio.fixture(autouse=True, loop_scope="session")
async def mock_network(monkeypatch):
    """Hech qanday test tashqi tarmoqqa chiqmasligi kafolatlanadi."""
    from app.bot import runtime
    from app.services import orders as orders_service
    from app.services import payments as payments_service

    async def noop(*args, **kwargs):
        return None

    async def ensure_ok(*args, **kwargs):
        return True, None

    monkeypatch.setattr(bot_factory, "validate_bot_token", _fake_validate_token)
    monkeypatch.setattr(bot_factory, "create_stars_invoice_link", _fake_invoice)
    monkeypatch.setattr(orders_service, "create_stars_invoice_link", _fake_invoice)
    monkeypatch.setattr(payments_service, "create_stars_invoice_link", _fake_invoice)
    monkeypatch.setattr(orders_service, "_notify_after_change", noop)
    monkeypatch.setattr(runtime, "ensure_instance", ensure_ok)
    monkeypatch.setattr(runtime, "stop_instance", noop)
    monkeypatch.setattr(runtime, "get_instance_bot", lambda bot_id: None)
    monkeypatch.setattr(runtime, "get_maker_bot", lambda: None)
    for method in ("send_message", "create_new_sticker_set", "add_sticker_to_set", "refund_star_payment",
                   "set_chat_menu_button", "delete_webhook", "get_me"):
        if method == "get_me":
            continue
        monkeypatch.setattr(Bot, method, AsyncMock(return_value=True))
    yield


def headers(uid: int) -> dict:
    return {"X-Dev-User-Id": str(uid)}
