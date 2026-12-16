import asyncio, logging
from aiogram import Dispatcher
from aiogram.types import Update
from sqlalchemy import select
from .db import SessionLocal
from .models import TBot
from . import config as C, services as S, security
from .botfactory import get_main, tenant_bot
from . import tenant, mainbot

log = logging.getLogger("runtime")
tenant_dp = Dispatcher()
tenant_dp.include_router(tenant.router)
main_dp = Dispatcher()
main_dp.include_router(mainbot.router)
_tasks: set = set()

def spawn(coro):
    t = asyncio.create_task(coro)
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)

async def _guard(coro):
    try:
        await coro
    except Exception as e:
        log.warning("update xato: %s %s", type(e).__name__, str(e)[:200])

def feed_main(data: dict):
    bot = get_main()
    spawn(_guard(main_dp.feed_update(bot, Update.model_validate(data, context={"bot": bot}))))

async def feed_tenant(bot_id: int, data: dict, secret: str):
    async with SessionLocal() as s:
        row = await s.get(TBot, bot_id)
    if not row or secret != row.secret:
        return False
    if not S.runnable(row):
        return True
    bot = tenant_bot(row)
    spawn(_guard(tenant_dp.feed_update(bot, Update.model_validate(data, context={"bot": bot}), tenant_id=row.id)))
    return True

async def _restore_hooks():
    async with SessionLocal() as s:
        rows = (await s.execute(select(TBot).where(TBot.status == "active"))).scalars().all()
    sem = asyncio.Semaphore(5)
    async def one(r):
        async with sem:
            try:
                info = await tenant_bot(r).get_webhook_info()
                if info.url != f"{C.BASE}/wh/{r.id}":
                    await S.set_hook(r)
            except Exception as e:
                log.warning("hook tiklash bot=%s: %s", r.id, type(e).__name__)
    await asyncio.gather(*(one(r) for r in rows))

STATUS = {"bot": "", "webhook": "", "error": "", "pending": 0}

async def ensure_main_hook(force=False):
    """Asosiy bot webhook'ini tekshiradi; manzil boshqacha bo'lsa (yoki force) qayta o'rnatadi."""
    bot = get_main()
    url = f"{C.BASE}/wh/main"
    info = await bot.get_webhook_info()
    if force or info.url != url:
        await bot.set_webhook(url, secret_token=security.hook_secret("main"), allowed_updates=["message", "callback_query"])
        info = await bot.get_webhook_info()
    STATUS.update(webhook=info.url, error=info.last_error_message or "", pending=info.pending_update_count)
    if info.url != url:
        log.error("Webhook kutilgan manzilga o'rnatilmadi: %s", info.url)
    else:
        log.info("Webhook tayyor: %s | kutilayotgan: %s | oxirgi xato: %s", info.url, info.pending_update_count, info.last_error_message or "yo'q")
    return info

async def startup():
    log.info("Webhook bazaviy manzili: %s (manba: %s)", C.BASE, C.BASE_SOURCE)
    try:
        me = await get_main().get_me()
        STATUS["bot"] = me.username or ""
        log.info("Bot tokeni to'g'ri: @%s", me.username)
    except Exception as e:
        STATUS["error"] = "BOT_TOKEN noto'g'ri yoki Telegram bilan aloqa yo'q"
        log.error("BOT_TOKEN tekshiruvi muvaffaqiyatsiz (%s). Tokenni @BotFather'dan qayta oling va Variables'da yangilang.", type(e).__name__)
        return
    try:
        await ensure_main_hook(force=True)
        from aiogram.types import BotCommand
        await get_main().set_my_commands([BotCommand(command=c, description=d) for c, d in [
            ("start", "Boshlash"), ("newbot", "Bot yaratish"), ("mybots", "Botlarim"), ("wallet", "Hamyon"), ("pay", "Obuna to'lash"), ("ref", "Referal havola")]])
    except Exception as e:
        log.error("Telegram webhook o'rnatilmadi (%s). WEBHOOK_BASE_URL/domenni tekshiring.", type(e).__name__)
        return
    spawn(_restore_hooks())

async def shutdown():
    for t in list(_tasks):
        t.cancel()
    try:
        await get_main().session.close()
    except Exception:
        pass
