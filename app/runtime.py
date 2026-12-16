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

async def startup():
    try:
        await get_main().set_webhook(f"{C.BASE}/wh/main", secret_token=security.hook_secret("main"), allowed_updates=["message", "callback_query"])
    except Exception as e:
        log.error("Telegram webhook o'rnatilmadi (%s). BOT_TOKEN va WEBHOOK_BASE_URL ni tekshiring.", type(e).__name__)
        return
    try:
        from aiogram.types import BotCommand
        await get_main().set_my_commands([BotCommand(command=c, description=d) for c, d in [
            ("start", "Boshlash"), ("newbot", "Bot yaratish"), ("mybots", "Botlarim"), ("wallet", "Hamyon"), ("pay", "Obuna to'lash"), ("ref", "Referal havola")]])
    except Exception:
        pass
    spawn(_restore_hooks())

async def shutdown():
    for t in list(_tasks):
        t.cancel()
    try:
        await get_main().session.close()
    except Exception:
        pass
