import asyncio, logging
from datetime import datetime, timedelta
from sqlalchemy import select
from .db import SessionLocal
from .models import *
from . import services as S, config as C
from .botfactory import notify

log = logging.getLogger("sched")

async def tick():
    now = datetime.utcnow()
    try:  # domen o'zgargan yoki webhook o'chib qolgan bo'lsa, o'zi tiklaydi
        from . import runtime
        await runtime.ensure_main_hook()
        if runtime.STATUS.get('selfcheck') != 'ok':
            await runtime.selfcheck()
    except Exception as e:
        log.warning("webhook tekshiruvi: %s", type(e).__name__)
    async with SessionLocal() as s:
        bots = (await s.execute(select(TBot).where(TBot.status == "active"))).scalars().all()
        for t in bots:
            left = t.expires - now
            if left <= timedelta(0):
                t.status = "expired"
                await s.commit()
                await S.del_hook(t)
                await notify(t.owner_id, f"⛔ @{t.username} to'xtatildi: obuna muddati tugadi.\nTo'lov qilsangiz bot qayta ishga tushadi (Mini App → Botlarim yoki /pay {t.id}).")
                continue
            kind = "sinov" if not t.paid_once else "obuna"
            if left <= timedelta(days=1) and not t.warn1:
                t.warn1 = True
                await s.commit()
                await notify(t.owner_id, f"⚠️ @{t.username}: {kind} tugashiga 1 kun qoldi. /pay {t.id}")
            elif left <= timedelta(days=2) and not t.warn2:
                t.warn2 = True
                await s.commit()
                await notify(t.owner_id, f"⏰ @{t.username}: {kind} tugashiga 2 kun qoldi. /pay {t.id}")
    # tugagan konkurslarni avtomatik yakunlash
    from .tenant import finish_contest
    async with SessionLocal() as s:
        cs = (await s.execute(select(Contest).where(Contest.status == "active", Contest.ends < now))).scalars().all()
        for c in cs:
            t = await s.get(TBot, c.bot_id)
            if t and S.runnable(t):
                try:
                    await finish_contest(t, c.id)
                except Exception as e:
                    log.warning("contest %s: %s", c.id, type(e).__name__)

async def loop():
    await asyncio.sleep(10)
    while True:
        try:
            await tick()
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.error("scheduler: %s", type(e).__name__)
        await asyncio.sleep(300)
