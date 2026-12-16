import asyncio, logging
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

@asynccontextmanager
async def lifespan(app):
    app.state.setup = []
    task = None
    problems = security.check_config()
    if problems:
        fail(app, problems)
        yield
        return
    try:
        security.fernet()
    except Exception as e:
        fail(app, [("ENCRYPTION_KEY", str(e))])
        yield
        return
    try:
        await db.init()
    except Exception as e:
        fail(app, [("DATABASE_URL", f"Ma'lumotlar bazasiga ulanib bo'lmadi ({type(e).__name__}). Postgres reference to'g'riligini tekshiring.")])
        yield
        return
    # Kalit avvalgisidan farq qilsa, saqlangan bot tokenlari ochilmay qoladi — buni oldindan to'xtatamiz
    from sqlalchemy import select, func
    from app.models import TBot
    async with db.SessionLocal() as s:
        fp, old = security.key_fingerprint(), await S.get_setting(s, "enc_fp")
        n = (await s.execute(select(func.count()).select_from(TBot))).scalar()
        if old and old != fp and n:
            fail(app, [("ENCRYPTION_KEY", f"Avvalgi kalitdan farq qiladi. Bazada {n} ta bot tokeni shu eski kalit bilan shifrlangan. Eski ENCRYPTION_KEY ni qaytaring.")])
            yield
            return
        if old != fp:
            await S.set_setting(s, "enc_fp", fp)
            await s.commit()
    await runtime.startup()
    task = asyncio.create_task(scheduler.loop())
    log.info("ISMOIL BOT MAKER ishga tushdi: %s", C.BASE)
    yield
    task.cancel()
    await runtime.shutdown()

app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

SETUP_HTML = """<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>Sozlash kerak</title>
<body style="font:16px system-ui;background:#0b0b10;color:#f2f2f7;padding:20px;max-width:640px;margin:auto"><h2 style="color:#22e07a">⚙️ ISMOIL BOT MAKER — sozlash kerak</h2>
<p>Railway → Service → <b>Variables</b> bo'limida quyidagilarni tuzating, so'ng qayta deploy qiling:</p>%s"""

@app.middleware("http")
async def setup_guard(request: Request, call_next):
    if getattr(app.state, "setup", None) and request.url.path != "/health":
        if request.method == "GET" and "text/html" in request.headers.get("accept", ""):
            items = "".join(f"<p><b>{k}</b><br><span style='color:#ff8fa3'>{v}</span></p>" for k, v in app.state.setup)
            return HTMLResponse(SETUP_HTML % items, status_code=503)
        return JSONResponse({"detail": "Server sozlanmagan"}, status_code=503)
    return await call_next(request)

from app.api import user as user_api, admin as admin_api
app.include_router(user_api.router, prefix="/api")
app.include_router(admin_api.router, prefix="/api/admin")

@app.get("/health")
async def health():
    st = getattr(app.state, "setup", [])
    return {"ok": True, "status": "setup_required" if st else "running", "missing": [k for k, _ in st]}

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
