import logging
from dataclasses import dataclass

from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from fastapi import Depends, HTTPException, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot import runtime
from app.config import get_settings
from app.constants import BOT_TYPES, MAKER_SCOPE, SLUG_TO_TYPE
from app.database import get_session
from app.models import BotInstance, User
from app.security import decrypt_text, validate_init_data
from app.services.common import (
    all_settings, bot_is_expired, bot_scope, channels_for_scope, check_mandatory_subscription,
    ensure_user, get_setting, is_admin_user, public_user,
)

log = logging.getLogger(__name__)


@dataclass
class Ctx:
    request: Request
    session: AsyncSession
    user: User
    is_admin: bool
    is_owner: bool
    bot: BotInstance | None
    api_bot: Bot | None
    scope: str
    slug: str
    dev_mode: bool

    @property
    def manager(self) -> bool:
        return self.is_admin or self.is_owner


def err(status: int, message: str, code: str = "error", **extra):
    detail = {"message": message, "code": code}
    detail.update(extra)
    raise HTTPException(status_code=status, detail=detail)


def auth_token_from_request(request: Request) -> str:
    init_data = request.headers.get("x-telegram-init-data", "")
    if not init_data:
        auth = request.headers.get("authorization", "")
        if auth.lower().startswith("tma "):
            init_data = auth[4:].strip()
    return init_data


async def _authenticate(request: Request, session: AsyncSession, bot_token: str, scope: str) -> tuple[User, bool, bool]:
    settings = get_settings()
    dev_mode = settings.dev_mode
    dev_id = request.headers.get("x-dev-user-id") if dev_mode else None
    if dev_id:
        try:
            tg_id = int(dev_id)
        except ValueError:
            err(400, "X-Dev-User-Id noto'g'ri", "bad_dev_header")
        tg_user = {
            "id": tg_id,
            "first_name": (request.headers.get("x-dev-first-name") or f"Dev {tg_id}")[:128],
            "username": request.headers.get("x-dev-username") or f"dev_{tg_id}",
            "photo_url": request.headers.get("x-dev-photo") or None,
        }
    else:
        init_data = auth_token_from_request(request)
        if not init_data:
            err(401, "Telegram initData topilmadi. Ilovani Telegram ichidan oching.", "auth_required")
        if not bot_token:
            err(503, "Bot tokeni serverda sozlanmagan.", "bot_not_configured")
        try:
            tg_user = validate_init_data(init_data, bot_token, max_age=settings.webapp_auth_max_age)
        except ValueError as exc:
            err(401, str(exc), "invalid_init_data")
    user, _ = await ensure_user(session, tg_user, commit=True)
    if user.is_blocked:
        err(403, "Hisobingiz bloklangan. Admin bilan bog'laning.", "user_blocked")
    is_admin = await is_admin_user(session, user)
    return user, is_admin, dev_mode


def _make_bot(token: str) -> Bot:
    return Bot(token=token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))


async def get_maker_ctx(request: Request, session: AsyncSession = Depends(get_session)):
    settings = get_settings()
    user, is_admin, dev_mode = await _authenticate(request, session, settings.bot_token, MAKER_SCOPE)
    api_bot = runtime.get_maker_bot()
    temp_bot: Bot | None = None
    if api_bot is None and settings.bot_token:
        temp_bot = _make_bot(settings.bot_token)
        api_bot = temp_bot
    ctx = Ctx(request=request, session=session, user=user, is_admin=is_admin, is_owner=True,
              bot=None, api_bot=api_bot, scope=MAKER_SCOPE, slug="maker", dev_mode=dev_mode)
    try:
        yield ctx
    finally:
        if temp_bot is not None:
            try:
                await temp_bot.session.close()
            except Exception:  # noqa: BLE001
                pass


async def get_admin_ctx(ctx: Ctx = Depends(get_maker_ctx)) -> Ctx:
    if not ctx.is_admin:
        err(403, "Bu bo'lim faqat administratorlar uchun.", "admin_required")
    ctx.is_owner = True
    return ctx


async def _child_ctx_gen(slug: str, bot_id: int, request: Request, session: AsyncSession):
    settings = get_settings()
    bot_type = SLUG_TO_TYPE.get(slug)
    if bot_type is None:
        err(404, "Mini App topilmadi", "app_not_found")
    row = await session.get(BotInstance, bot_id)
    if row is None or row.deleted_at is not None or row.bot_type != bot_type:
        err(404, "Bot topilmadi yoki bu Mini App'ga ulanmagan.", "bot_not_found")
    token = ""
    temp_bot: Bot | None = None
    try:
        token = decrypt_text(row.token_encrypted) if row.token_encrypted else ""
    except Exception as exc:  # noqa: BLE001
        log.warning("Cannot decrypt token for bot %s: %s", row.id, exc)
    # In dev mode, allow access without a real token (no Telegram network calls).
    auth_token = token
    if settings.dev_mode and not auth_token:
        auth_token = "__dev__"
    user, is_admin, dev_mode = await _authenticate(request, session, auth_token, bot_scope(row.id))
    is_owner = row.owner_id == user.id
    api_bot = runtime.get_instance_bot(row.id)
    if api_bot is None and token and not settings.dev_mode:
        temp_bot = _make_bot(token)
        api_bot = temp_bot
    elif api_bot is None and token and settings.dev_mode:
        # Dev mode may still have a real token; build a temp bot for invoice/channel operations.
        temp_bot = _make_bot(token)
        api_bot = temp_bot
    ctx = Ctx(request=request, session=session, user=user, is_admin=is_admin, is_owner=is_owner,
              bot=row, api_bot=api_bot, scope=bot_scope(row.id), slug=slug, dev_mode=dev_mode)
    try:
        yield ctx
    finally:
        if temp_bot is not None:
            try:
                await temp_bot.session.close()
            except Exception:  # noqa: BLE001
                pass


async def _child_ctx_dep(slug: str, request: Request, bot: int = Query(...),
                         session: AsyncSession = Depends(get_session)):
    async for ctx in _child_ctx_gen(slug, int(bot), request, session):
        yield ctx


def child_ctx_dep(slug_const: str):
    async def dep(request: Request, bot: int = Query(...), session: AsyncSession = Depends(get_session)):
        async for ctx in _child_ctx_gen(slug_const, int(bot), request, session):
            yield ctx
    return dep


def need_bot(ctx: Ctx) -> Bot:
    if ctx.api_bot is None:
        err(503, "Telegram bot tokeni sozlanmagan. Bot egasi sozlamalarni tekshirsin.", "bot_not_configured")
    return ctx.api_bot


async def require_active(ctx: Ctx) -> None:
    settings_data = await all_settings(ctx.session)
    if settings_data.get("maintenance_mode") and not ctx.manager:
        err(503, settings_data.get("maintenance_text") or "🛠 Texnik ish olib borilmoqda.", "maintenance")
    if ctx.bot is not None and bot_is_expired(ctx.bot) and not ctx.manager:
        err(402, "Bot obunasi muddati tugagan. Bot egasi obunani yangilashi kerak.", "subscription_expired")
    if ctx.bot is not None and ctx.bot.status == "suspended" and not ctx.manager:
        err(403, "Bot administrator tomonidan vaqtincha to'xtatilgan.", "bot_suspended")


async def require_manager(ctx: Ctx) -> None:
    if ctx.bot is None:
        if not ctx.is_admin:
            err(403, "Ruxsat yo'q", "forbidden")
        return
    if not ctx.manager:
        err(403, "Bu amal faqat bot egasi yoki administrator uchun.", "manager_required")


async def require_subscribed(ctx: Ctx) -> None:
    channels = [c for c in await channels_for_scope(ctx.session, ctx.scope, "mandatory") if c.enabled]
    if not channels:
        return
    if ctx.api_bot is None:
        if ctx.dev_mode:
            return
        err(503, "Majburiy obunani tekshirish uchun bot tokeni sozlanmagan.", "bot_not_configured")
    missing = await check_mandatory_subscription(ctx.session, ctx.scope, ctx.api_bot, ctx.user.telegram_id)
    if missing:
        err(403, "Majburiy obunalarni bajaring.", "subscription_required", channels=missing)


async def customer_guard(ctx: Ctx) -> None:
    """Common guard for customer-facing Mini App endpoints."""
    await require_active(ctx)
    await require_subscribed(ctx)


async def manager_guard(ctx: Ctx) -> None:
    await require_manager(ctx)


def tg_user_brief(user: User) -> dict:
    return public_user(user)


def base_config(ctx: Ctx, app_title: str, app_emoji: str, accent: str) -> dict:
    settings = get_settings()
    data = {
        "app": ctx.slug, "title": app_title, "emoji": app_emoji, "accent": accent,
        "dev_mode": ctx.dev_mode,
        "user": public_user(ctx.user),
        "is_admin": ctx.is_admin, "is_owner": ctx.is_owner, "is_manager": ctx.manager,
        "referral_url": settings.app_url(ctx.slug, ctx.bot.id) + "&page=referral" if ctx.bot else settings.app_url("maker") + "?page=referral",
    }
    if ctx.bot is not None:
        slug = ctx.slug
        data["bot"] = {
            "id": ctx.bot.id, "name": ctx.bot.name, "username": ctx.bot.username,
            "type": ctx.bot.bot_type, "type_name": BOT_TYPES[ctx.bot.bot_type]["name"],
            "type_emoji": BOT_TYPES[ctx.bot.bot_type]["emoji"],
            "description": ctx.bot.description, "start_message": ctx.bot.start_message,
            "buttons": ctx.bot.buttons or [], "settings": ctx.bot.settings or {},
            "status": ctx.bot.status, "expired": bot_is_expired(ctx.bot),
            "subscription_end": ctx.bot.subscription_end.isoformat() if ctx.bot.subscription_end else None,
            "mini_app_url": settings.app_url(slug, ctx.bot.id),
        }
    elif ctx.slug != "admin":
        data["bot"] = {
            "id": None, "name": "Telegram Maker Bot", "username": "",
            "mini_app_url": settings.app_url("maker"),
            "maker_username": None,
        }
    return data


async def log_audit(session: AsyncSession, text: str) -> None:
    log.info("AUDIT %s", text)
