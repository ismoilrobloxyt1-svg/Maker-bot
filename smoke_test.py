"""Codespaces'da ishga tushirish oldidan o'zini-o'zi tekshirish:  bash setup_dev.sh
    pip install -r requirements.txt httpx
    python smoke_test.py
Telegram tarmog'iga chiqmaydi, vaqtinchalik SQLite bazadan foydalanadi."""
import sys
if not ((3, 11) <= sys.version_info[:2] <= (3, 13)):
    print(f"❌ Python {sys.version.split()[0]} mos emas (kerak: 3.11–3.13). Bu versiyaga tayyor kutubxona yo'q, shuning uchun 'pydantic-core' qurilmaydi.\n   Yechim: bash setup_dev.sh   (kerakli Python'ni o'zi o'rnatadi)")
    sys.exit(2)
try:
    import aiogram, fastapi, sqlalchemy, aiosqlite, cryptography, aiohttp, httpx  # noqa
except ImportError as _e:
    print(f"❌ Kutubxona o'rnatilmagan: {_e.name}\n   Yechim: bash setup_dev.sh   (yoki: pip install --prefer-binary -r requirements-dev.txt)")
    sys.exit(2)
import asyncio, hashlib, hmac, json, os, sys, time
from datetime import datetime, timedelta
from urllib.parse import urlencode

TOKEN = "123456789:AAFakeTokenForSmokeTest_xxxxxxxxxxxxxxx"
for f in ("smoke.db",):
    if os.path.exists(f):
        os.remove(f)
os.environ.update(BOT_TOKEN=TOKEN, ADMIN_IDS="1", WEBHOOK_BASE_URL="https://smoketest.up.railway.app",
                  ENCRYPTION_KEY="smoke-test-key-smoke-test-key-123456", DATABASE_URL="sqlite+aiosqlite:///./smoke.db")
os.environ.pop("RAILWAY_ENVIRONMENT", None)

ok_n = bad_n = 0
def check(name, cond, extra=""):
    global ok_n, bad_n
    if cond:
        ok_n += 1; print("  ✅", name)
    else:
        bad_n += 1; print("  ❌", name, extra)

def init_data(uid, token=TOKEN):
    d = {"user": json.dumps({"id": uid, "first_name": "T"}), "auth_date": str(int(time.time()))}
    chk = "\n".join(f"{k}={v}" for k, v in sorted(d.items()))
    sec = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    d["hash"] = hmac.new(sec, chk.encode(), hashlib.sha256).hexdigest()
    return urlencode(d)


# ---- Telegram'siz sinash uchun soxta sessiya ----
FAKE_OK = True
try:
    from aiogram import Bot
    from aiogram.client.default import DefaultBotProperties
    from aiogram.enums import ParseMode
    from aiogram.client.session.base import BaseSession
    from aiogram.methods import GetMe, SendMessage, GetChatMember
    from aiogram.types import User as TgUser, Message as TgMessage, Chat, ChatMemberMember, ChatMemberLeft

    class FakeSession(BaseSession):
        def __init__(self):
            super().__init__()
            self.sent, self.members = [], set()
        async def close(self):
            pass
        async def stream_content(self, *a, **k):
            if False:
                yield b""
        async def make_request(self, bot, method, timeout=None):
            self.sent.append(method)
            me = TgUser(id=42, is_bot=True, first_name="B", username="smoke_bot")
            if isinstance(method, GetMe):
                return me
            if isinstance(method, GetChatMember):
                u = TgUser(id=method.user_id, is_bot=False, first_name="U")
                return ChatMemberMember(status="member", user=u) if method.user_id in self.members else ChatMemberLeft(status="left", user=u)
            if isinstance(method, SendMessage):
                return TgMessage(message_id=1, date=datetime.now(), chat=Chat(id=method.chat_id, type="private"), text=method.text)
            return True
except Exception as e:  # noqa
    FAKE_OK = False
    FAKE_ERR = f"{type(e).__name__}: {e}"

def upd(n, uid, text):
    m = {"message_id": n, "date": int(time.time()), "chat": {"id": uid, "type": "private"},
         "from": {"id": uid, "is_bot": False, "first_name": "Tester"}, "text": text}
    if text.startswith("/"):
        m["entities"] = [{"offset": 0, "length": len(text.split()[0]), "type": "bot_command"}]
    return {"update_id": n, "message": m}

def got(fake, uid, needle, tries=50):
    for _ in range(tries):
        if any(isinstance(x, SendMessage) and x.chat_id == uid and needle in (x.text or "") for x in list(fake.sent)):
            return True
        time.sleep(0.1)
    return False

print("1) Modullar import qilinmoqda")
from app import runtime, security, services as S, tenant, mainbot, scheduler
from app.api import user, admin
async def _noop(): pass
runtime.startup = _noop  # Telegram'ga ulanmaymiz
import main
check("barcha modullar import bo'ldi", True)

print("2) Biznes mantiq (baza)")
from app.db import SessionLocal
from app.models import *
async def logic():
    async with SessionLocal() as s:
        a = await S.ensure_user(s, 10, "A"); b = await S.ensure_user(s, 11, "B", None, 10)
        check("referal bog'landi", b.ref_by == 10)
        s2 = await S.ensure_user(s, 12, "C", None, 12)
        check("o'zini o'zi taklif qilish bloklandi", s2.ref_by is None)
        t = TBot(owner_id=11, type="smm", token_enc=security.enc("1:x"), token_hash=security.sha("tok1"), secret="s" * 20,
                 expires=datetime.utcnow() + timedelta(days=7), cfg={})
        s.add(t); await s.flush()
        pay = Payment(user_id=11, bot_id=t.id, kind="sub", amount=5000)
        s.add(pay); await s.flush()
        old = t.expires
        await S.approve_payment(s, pay)
        check("to'lovdan keyin obuna uzaydi", t.expires > old + timedelta(days=29))
        check("referal komissiyasi hisoblandi (10%)", a.earn == 500, a.earn)
        await S.refund_payment(s, pay)
        check("to'lov qaytarilganda komissiya bekor", a.earn == 0 and pay.status == "refunded")
        # promo
        s.add(Promo(bot_id=None, code="TEST", kind="percent", value=20, per_user=1)); await s.commit()
        p, err = await S.check_promo(s, None, "test", 11)
        check("promo topildi, 20% chegirma", p and S.discount(p, 5000) == 1000)
        s.add(PromoUse(promo_id=p.id, user_id=11)); p.used += 1; await s.commit()
        p2, err2 = await S.check_promo(s, None, "TEST", 11)
        check("promo userga limit ishladi", p2 is None and err2)
        # tenant buyurtma
        bu = BUser(bot_id=t.id, tg_id=99, balance=10000); s.add(bu); s.add(BUser(bot_id=t.id, tg_id=11, balance=100000)); await s.flush()
        o, e = await tenant.place_order(s, t, bu, "UC 60", 6000)
        check("buyurtma yaratildi, balans yechildi", o and bu.balance == 4000, e)
        o2, e2 = await tenant.place_order(s, t, bu, "UC 600", 60000)
        check("balans yetmasa rad etiladi", o2 is None and e2)
        # kanal ajratish: sub kanali hech qachon xabar olmaydi
        t.sub_channel = "-100111"; t.order_channel = "-100111"
        r = await S.channel_send(t, "orders", "x"); r2 = await S.channel_send(t, "sub", "x")
        check("obuna kanaliga post yuborilmaydi", r is None and r2 is None)
        t.sub_channel = "-100777"; t.order_channel = None; TENANT["id"] = t.id; TENANT["secret"] = t.secret
        await s.commit()
        # tenant ma'lumotlari ajratilgan
        t2 = TBot(owner_id=11, type="movie", token_enc=security.enc("2:x"), token_hash=security.sha("tok2"), secret="q" * 20,
                  expires=datetime.utcnow() + timedelta(days=7), cfg={}); s.add(t2); await s.flush()
        n = (await s.execute(select(func.count()).select_from(Order).where(Order.bot_id == t2.id))).scalar()
        check("boshqa botning buyurtmalari aralashmaydi", n == 0)
from sqlalchemy import select, func
TENANT = {}
from app import db
async def run_logic():
    await db.init()
    await logic()
    await db.engine.dispose()  # keyingi bo'lim boshqa event loop'da ishlaydi
asyncio.run(run_logic())


print("3) Server va API")
from fastapi.testclient import TestClient
with TestClient(main.app) as c:
    for _ in range(100):
        h = c.get("/health").json()
        if h["status"] != "starting":
            break
        time.sleep(0.2)
    check("/health running", h["status"] == "running", h)
    check("/health: ilova nomi va build ma'lumoti", h.get("app") == "ismoil-bot-maker" and "build" in h and "selfcheck" in h, h)
    paths = {(m, r.path) for r in main.app.routes for m in (getattr(r, "methods", None) or [])}
    check("route: POST /wh/main mavjud", ("POST", "/wh/main") in paths)
    check("route: POST /wh/{bot_id} mavjud", ("POST", "/wh/{bot_id}") in paths)
    rg = c.get("/wh/main")
    check("GET /wh/main diagnostika 200 (404 emas)", rg.status_code == 200 and rg.json().get("endpoint") == "/wh/main", rg.text[:100])
    check("POST /wh/main noto'g'ri secret → 403 (404 emas)", c.post("/wh/main", json={}, headers={"X-Telegram-Bot-Api-Secret-Token": "bad"}).status_code == 403)
    check("/ sahifa ochiladi", c.get("/").status_code == 200)
    check("initData siz /api/me → 401", c.get("/api/me").status_code == 401)
    check("soxta initData → 401", c.get("/api/me", headers={"X-Init-Data": "user=%7B%7D&hash=0"}).status_code == 401)
    check("tokensiz /admin → 404", c.get("/admin").status_code == 404)
    check("soxta token bilan /admin → 404", c.get("/admin?t=1.9999999999.abc").status_code == 404)
    check("admin tokeni bilan /admin → 200", c.get("/admin?t=" + security.sign_token(1)).status_code == 200)
    check("oddiy user tokeni bilan /admin → 404", c.get("/admin?t=" + security.sign_token(555)).status_code == 404)
    check("admin API oddiy userga yopiq (404)", c.get("/api/admin/whoami", headers={"X-Init-Data": init_data(555)}).status_code == 404)
    r = c.get("/api/admin/whoami", headers={"X-Init-Data": init_data(1)})
    check("admin API adminga ochiq", r.status_code == 200 and r.json()["super"], r.text)
    r = c.get("/api/admin/dashboard", headers={"X-Init-Data": init_data(1)})
    check("dashboard", r.status_code == 200, r.text)
    for ep in ("bots", "users", "payments", "withdrawals", "orders", "promos", "channels", "prices", "admins", "stats", "commissions"):
        r = c.get("/api/admin/" + ep, headers={"X-Init-Data": init_data(1)})
        check(f"admin /{ep}", r.status_code == 200, r.text[:150])
    r = c.post("/api/admin/prices", json={"type": "kino", "price": 5000}, headers={"X-Init-Data": init_data(1)})
    check("noto'g'ri tur rad etiladi", r.status_code == 400)
    r = c.post("/api/admin/prices", json={"type": "movie", "price": 99999}, headers={"X-Init-Data": init_data(1)})
    check("narx chegarasi (10 000 dan yuqori) rad etiladi", r.status_code == 400)
    r = c.post("/api/admin/prices", json={"type": "movie", "price": 4500}, headers={"X-Init-Data": init_data(1)})
    check("narx o'zgartirildi", r.status_code == 200)

    print("4) Telegram webhook va /start (soxta Telegram bilan)")
    if not FAKE_OK:
        check("soxta sessiya tayyorlandi", False, FAKE_ERR)
    else:
        try:
            from app import botfactory
            fm, ft = FakeSession(), FakeSession()
            botfactory.main_bot = Bot(TOKEN, session=fm, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
            botfactory._cache[TENANT["id"]] = Bot("222222222:AAFakeTenantTokenForSmokeTest_xxxxxxxxxx", session=ft, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
            sec = security.hook_secret("main")
            check("noto'g'ri webhook secret → 403", c.post("/wh/main", json=upd(1, 777, "/start"), headers={"X-Telegram-Bot-Api-Secret-Token": "bad"}).status_code == 403)
            r = c.post("/wh/main", json=upd(2, 777, "/start"), headers={"X-Telegram-Bot-Api-Secret-Token": sec})
            check("asosiy bot webhook qabul qildi (200)", r.status_code == 200)
            check("asosiy bot /start ga javob berdi", got(fm, 777, "ISMOIL BOT MAKER"))
            h = {"X-Telegram-Bot-Api-Secret-Token": TENANT["secret"]}
            tid = TENANT["id"]
            check("tenant: noto'g'ri secret → 403", c.post(f"/wh/{tid}", json=upd(3, 11, "/start"), headers={"X-Telegram-Bot-Api-Secret-Token": "bad"}).status_code == 403)
            c.post(f"/wh/{tid}", json=upd(4, 11, "/start"), headers=h)
            check("tenant: bot egasi /start ga javob oldi", got(ft, 11, "Xush kelibsiz"))
            c.post(f"/wh/{tid}", json=upd(5, 556, "/start"), headers=h)
            check("majburiy obuna: obunasiz foydalanuvchi bloklandi", got(ft, 556, "obuna bo'ling"))
            check("   (obunasizga xush kelibsiz matni yuborilmadi)", not any(isinstance(x, SendMessage) and x.chat_id == 556 and "Xush kelibsiz" in (x.text or "") for x in ft.sent))
            ft.members.add(556)
            c.post(f"/wh/{tid}", json=upd(6, 556, "/start"), headers=h)
            check("obuna bo'lgach /start ishladi", got(ft, 556, "Xush kelibsiz"))
            c.post(f"/wh/{tid}", json=upd(7, 556, "\U0001F4B0 Balans"), headers=h)
            check("himoyalangan funksiya (Balans) ishladi", got(ft, 556, "Balans:"))
            ft.members.discard(556)
            n0 = len([x for x in ft.sent if isinstance(x, SendMessage) and x.chat_id == 556])
            c.post(f"/wh/{tid}", json=upd(8, 556, "\U0001F4B0 Balans"), headers=h)
            time.sleep(1.5)
            new = [x.text for x in ft.sent if isinstance(x, SendMessage) and x.chat_id == 556][n0:]
            check("kanaldan chiqqach har safar qayta bloklandi", any("obuna bo'ling" in (t or "") for t in new) and not any("Balans:" in (t or "") for t in new), new)
            # ---- Stars do'koni (Mini App API) ----
            HS = {"X-Init-Data": init_data(11, "1:x")}
            r = c.get(f"/api/shop/{tid}/info", headers=HS)
            check("Stars do'koni: info (narx 220, 50–100000)", r.status_code == 200 and r.json()["price"] == 220 and r.json()["min"] == 50, r.text[:150])
            check("Stars do'koni: initData siz → 401", c.get(f"/api/shop/{tid}/info").status_code == 401)
            check("Stars do'koni: boshqa bot tokeni bilan imzolangan initData → 401", c.get(f"/api/shop/{tid}/info", headers={"X-Init-Data": init_data(11, TOKEN)}).status_code == 401)
            check("Stars do'koni: 49 ta (min dan kam) rad etildi", c.post(f"/api/shop/{tid}/buy", json={"username": "durov_test", "qty": 49}, headers=HS).status_code == 422)
            check("Stars do'koni: noto'g'ri username rad etildi", c.post(f"/api/shop/{tid}/buy", json={"username": "ab_1_", "qty": 50}, headers=HS).status_code == 400)
            r = c.post(f"/api/shop/{tid}/buy", json={"username": "@durov_test", "qty": 50}, headers=HS)
            check("Stars do'koni: xarid (50 × 220 = 11 000, balans 89 000)", r.status_code == 200 and r.json()["amount"] == 11000 and r.json()["balance"] == 89000, r.text[:200])
            r = c.post(f"/api/shop/{tid}/buy", json={"username": "durov_test", "qty": 100000}, headers=HS)
            check("Stars do'koni: balans yetmasa rad etildi", r.status_code == 400, r.text[:150])
            r = c.post(f"/api/shop/{tid}/topup", json={"amount": 50000}, headers=HS)
            check("Stars do'koni: to'ldirish so'rovi", r.status_code == 200, r.text[:150])
            check("Stars do'koni: obunasiz foydalanuvchi bloklandi (403)", c.get(f"/api/shop/{tid}/info", headers={"X-Init-Data": init_data(556, "1:x")}).status_code == 403)
            check("Stars do'koni sahifasi ochiladi", c.get(f"/shop/{tid}").status_code == 200)
        except Exception as e:
            check("webhook testi", False, f"{type(e).__name__}: {e}")

print(f"\nNatija: {ok_n} ta o'tdi, {bad_n} ta xato")
sys.exit(1 if bad_n else 0)
