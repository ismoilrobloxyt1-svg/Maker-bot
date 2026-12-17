import asyncio, logging, os
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, HTTPException, Header
from fastapi.responses import FileResponse, JSONResponse, HTMLResponse
from app import config as C, db, runtime, scheduler, security, services as S

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("main")

def fail(app, problems):
    """Sozlama xatosi: ilova qulamaydi, aniq xabar loglarda va brauzerda ko'rinadi."""
    app.state.setup = problems
    log.error("=" * 60)
    log.error("ISMOIL BOT MAKER ishga tushmadi — sozlamalarni tuzating:")
    for k, v in problems:
        log.error("  • %s: %s", k, v)
    log.error("Railway → Service → Variables bo'limida kiriting va qayta deploy qiling.")
    log.error("=" * 60)

async def boot(app):
    """Og'ir ishga tushirish ishlari FONDA bajariladi: server darhol port ochadi,
    Railway healthcheck (/health) kechikmasdan javob oladi va konteyner o'ldirilmaydi."""
    try:
        routes = sorted(f"{'/'.join(sorted(r.methods - {'HEAD'}))} {r.path}" for r in app.routes if getattr(r, "methods", None) and r.path.startswith(("/wh", "/health")))
        log.info("Ilova: %s | build: %s | cwd: %s | webhook marshrutlari: %s", C.APP_NAME, C.BUILD, os.getcwd(), routes)
        if C.BASE_PATH_STRIPPED:
            log.warning("WEBHOOK_BASE_URL ichida yo'l bor edi — faqat domen ishlatiladi: %s", C.BASE)
        log.info("[1/5] Sozlamalar tekshirilmoqda")
        problems = security.check_config()
        if problems:
            return fail(app, problems)
        try:
            security.fernet()
        except Exception as e:
            return fail(app, [("ENCRYPTION_KEY", str(e))])

        log.info("[2/5] Ma'lumotlar bazasiga ulanilmoqda")
        last = None
        for i in range(1, 7):  # Postgres endi ishga tushayotgan bo'lishi mumkin
            try:
                await asyncio.wait_for(db.init(), 30)
                last = None
                break
            except asyncio.CancelledError:
                raise
            except Exception as e:
                last = e
                log.warning("Baza urinishi %d/6 muvaffaqiyatsiz: %s", i, type(e).__name__)
                await asyncio.sleep(3)
        if last is not None:
            return fail(app, [("DATABASE_URL", f"Ma'lumotlar bazasiga ulanib bo'lmadi ({type(last).__name__}). Postgres reference to'g'riligini tekshiring.")])

        log.info("[3/5] Shifrlash kaliti tekshirilmoqda")
        from sqlalchemy import select, func
        from app.models import TBot
        async with db.SessionLocal() as s:
            fp, old = security.key_fingerprint(), await S.get_setting(s, "enc_fp")
            n = (await s.execute(select(func.count()).select_from(TBot))).scalar()
            if old and old != fp and n:
                return fail(app, [("ENCRYPTION_KEY", f"Avvalgi kalitdan farq qiladi. Bazada {n} ta bot tokeni eski kalit bilan shifrlangan. Eski ENCRYPTION_KEY ni qaytaring.")])
            if old != fp:
                await S.set_setting(s, "enc_fp", fp)
                await s.commit()

        log.info("[4/5] Telegram webhook o'rnatilmoqda")
        await runtime.startup()

        log.info("[5/5] Rejalashtiruvchi ishga tushirilmoqda")
        app.state.sched = asyncio.create_task(scheduler.loop())
        app.state.ready = True
        log.info("ISMOIL BOT MAKER tayyor: %s", C.BASE)
    except asyncio.CancelledError:
        raise
    except Exception as e:
        fail(app, [("Ishga tushirish", f"{type(e).__name__}: {str(e)[:300]}")])

@asynccontextmanager
async def lifespan(app):
    security.install_log_mask()
    app.state.setup = []
    app.state.ready = False
    app.state.sched = None
    boot_task = asyncio.create_task(boot(app))
    yield
    log.info("To'xtatish signali qabul qilindi (Railway qayta deploy yoki to'xtatish). Resurslar yopilmoqda.")
    boot_task.cancel()
    if app.state.sched:
        app.state.sched.cancel()
    try:
        await runtime.shutdown()
    except Exception:
        pass

app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

PAGE = """<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>ISMOIL BOT MAKER</title>
<body style="font:16px system-ui;background:#0b0b10;color:#f2f2f7;padding:20px;max-width:640px;margin:auto"><h2 style="color:#22e07a">%s</h2>%s"""

@app.middleware("http")
async def guard(request: Request, call_next):
    if request.url.path == "/health":
        return await call_next(request)
    html = request.method == "GET" and "text/html" in request.headers.get("accept", "")
    if app.state.setup:
        if html:
            items = "".join(f"<p><b>{k}</b><br><span style='color:#ff8fa3'>{v}</span></p>" for k, v in app.state.setup)
            return HTMLResponse(PAGE % ("⚙️ Sozlash kerak", "<p>Railway → Service → <b>Variables</b> da tuzating va qayta deploy qiling:</p>" + items), status_code=503)
        return JSONResponse({"detail": "Server sozlanmagan"}, status_code=503)
    if not app.state.ready:
        if html:
            return HTMLResponse(PAGE % ("⏳ Ishga tushmoqda…", "<p>Bir necha soniyadan keyin sahifani yangilang.</p>"), status_code=503)
        return JSONResponse({"detail": "Server ishga tushmoqda"}, status_code=503, headers={"Retry-After": "5"})
    return await call_next(request)

from app.api import user as user_api, admin as admin_api, shop as shop_api
app.include_router(user_api.router, prefix="/api")
app.include_router(admin_api.router, prefix="/api/admin")
app.include_router(shop_api.router, prefix="/api/shop")

@app.get("/health")
async def health():
    st = app.state.setup
    return {"ok": True, "status": "setup_required" if st else ("running" if app.state.ready else "starting"), "missing": [k for k, _ in st],
            "bot": runtime.STATUS["bot"], "webhook_url": runtime.STATUS["webhook"], "webhook_error": runtime.STATUS["error"],
            "pending_updates": runtime.STATUS["pending"], "base_source": C.BASE_SOURCE, "base": C.BASE,
            "app": C.APP_NAME, "build": C.BUILD, "cwd": os.getcwd(), "selfcheck": runtime.STATUS["selfcheck"]}

@app.get("/wh/main")
async def wh_main_info():
    """Brauzerda tekshirish uchun: endpoint mavjudligini ko'rsatadi (Telegram POST yuboradi)."""
    return {"ok": True, "app": C.APP_NAME, "endpoint": "/wh/main", "accepts": "POST (Telegram)"}

@app.post("/wh/main")
async def wh_main(req: Request, x_telegram_bot_api_secret_token: str = Header("")):
    if x_telegram_bot_api_secret_token != security.hook_secret("main"):
        raise HTTPException(403)
    runtime.feed_main(await req.json())
    return {"ok": True}

@app.post("/wh/{bot_id}")
async def wh_tenant(bot_id: int, req: Request, x_telegram_bot_api_secret_token: str = Header("")):
    ok = await runtime.feed_tenant(bot_id, await req.json(), x_telegram_bot_api_secret_token)
    if not ok:
        raise HTTPException(403)
    return {"ok": True}

NOCACHE = {"Cache-Control": "no-store"}

@app.get("/")
@app.get("/app")
async def user_app():
    return FileResponse("static/index.html", headers=NOCACHE)

@app.get("/shop/{bid}")
async def shop_page(bid: int):
    return FileResponse("static/shop.html", headers=NOCACHE)

@app.get("/admin")
async def admin_page(t: str = ""):
    """Admin Mini App sahifasi faqat botdan berilgan imzolangan havola orqali ochiladi; aks holda 404."""
    uid = security.verify_token(t)
    if not uid:
        raise HTTPException(404)
    async with db.SessionLocal() as s:
        if not await S.is_admin(s, uid):
            raise HTTPException(404)
    return FileResponse("private/admin.html", headers=NOCACHE)
