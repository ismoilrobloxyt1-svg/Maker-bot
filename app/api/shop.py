"""SMM bot ichidagi 'Telegram Stars olish' Mini App uchun API.
initData shu botning o'z tokeni bilan tekshiriladi; narx, chegara va balans faqat server tomonida hisoblanadi."""
import re
from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from ..db import get_s
from ..models import *
from .. import services as S, security, tenant as T
from ..botfactory import tenant_bot

router = APIRouter()
UN = re.compile(r"^[A-Za-z][A-Za-z0-9_]{4,31}$")
QTY_MIN, QTY_MAX = 50, 100000

async def ctx(bid: int, x_init_data: str = Header(""), s=Depends(get_s)):
    t = await s.get(TBot, bid)
    if not t or t.type != "smm" or not S.runnable(t):
        raise HTTPException(404, "Do'kon topilmadi yoki to'xtatilgan")
    try:
        tok = security.dec(t.token_enc)
    except ValueError:
        raise HTTPException(503, "Server sozlanmagan")
    u = security.verify_init(x_init_data, tok)
    if not u:
        raise HTTPException(401, "Avtorizatsiya xato. Mini App'ni bot orqali oching")
    bu = (await s.execute(select(BUser).where(BUser.bot_id == t.id, BUser.tg_id == u["id"]))).scalar_one_or_none()
    if not bu:
        bu = BUser(bot_id=t.id, tg_id=u["id"], name=(u.get("first_name", "") + " " + u.get("last_name", "")).strip(), username=u.get("username"))
        s.add(bu)
        await s.flush()
    if bu.banned:
        raise HTTPException(403, "Siz bloklangansiz")
    owner = u["id"] == t.owner_id or u["id"] in t.cfg.get("admins", [])
    if t.sub_channel and not owner:  # majburiy obuna har bir so'rovda tekshiriladi
        ok, _ = await T.check_sub(tenant_bot(t), t.sub_channel, u["id"])
        if not ok:
            raise HTTPException(403, "Avval kanalga obuna bo'ling, so'ng qayta urinib ko'ring")
    await s.commit()
    return t, bu

def price_of(t):
    try:
        return max(1, int(float(t.cfg.get("star_price", 220))))
    except Exception:
        return 220

@router.get("/{bid}/info")
async def info(bid: int, c=Depends(ctx), s=Depends(get_s)):
    t, bu = c
    os_ = (await s.execute(select(Order).where(Order.bot_id == t.id, Order.user_id == bu.tg_id, Order.kind != "topup").order_by(Order.id.desc()).limit(10))).scalars().all()
    return {"title": t.cfg.get("title") or t.name, "bot": t.username, "price": price_of(t), "min": QTY_MIN, "max": QTY_MAX,
            "balance": bu.balance, "id": bu.tg_id, "name": bu.name, "card": t.cfg.get("card", ""), "contact": t.cfg.get("contact", ""),
            "orders": [{"id": o.id, "title": o.title, "amount": o.amount, "status": o.status, "created": o.created.isoformat()} for o in os_]}

class Chk(BaseModel):
    username: str = Field(min_length=1, max_length=40)

@router.post("/{bid}/check")
async def check(bid: int, r: Chk, c=Depends(ctx)):
    t, _ = c
    un = r.username.strip().lstrip("@")
    if not UN.match(un):
        raise HTTPException(400, "Username 5–32 belgi: lotin harf, raqam, _ ; harf bilan boshlansin")
    try:  # Bot API faqat ba'zi username'larni topa oladi (kanal/guruh/bot yoki bot bilan aloqada bo'lgan akkaunt)
        chat = await tenant_bot(t).get_chat("@" + un)
        name = getattr(chat, "title", None) or " ".join(x for x in (getattr(chat, "first_name", None), getattr(chat, "last_name", None)) if x) or un
        return {"ok": True, "verified": True, "name": name, "username": un}
    except Exception:
        return {"ok": True, "verified": False, "username": un,
                "note": "Format to'g'ri. Telegram bu username'ni bot orqali tasdiqlay olmadi — to'g'ri yozganingizni tekshiring."}

class Buy(BaseModel):
    username: str = Field(min_length=5, max_length=33)
    qty: int = Field(ge=QTY_MIN, le=QTY_MAX)

@router.post("/{bid}/buy")
async def buy(bid: int, r: Buy, c=Depends(ctx), s=Depends(get_s)):
    t, bu = c
    un = r.username.strip().lstrip("@")
    if not UN.match(un):
        raise HTTPException(400, "Username noto'g'ri")
    amount = price_of(t) * r.qty  # narx faqat serverda hisoblanadi
    bu = await s.get(BUser, bu.id, with_for_update=True)
    o, err = await T.place_order(s, t, bu, f"⭐ {r.qty} Stars → @{un}", amount, "order", None, extra={"username": un, "qty": r.qty, "type": "stars"})
    if err:
        raise HTTPException(400, err.replace("❌ ", ""))
    await T.notify_owner(t, o)
    await T.post_order_channel(t, o)
    await T.receipt(t, o)
    return {"ok": True, "order_id": o.id, "amount": o.amount, "balance": bu.balance}

class TopUp(BaseModel):
    amount: int = Field(ge=1000, le=50_000_000)

@router.post("/{bid}/topup")
async def topup(bid: int, r: TopUp, c=Depends(ctx), s=Depends(get_s)):
    t, bu = c
    o = Order(bot_id=t.id, user_id=bu.tg_id, kind="topup", title=f"Balans to'ldirish {r.amount:,}".replace(",", " "), amount=r.amount, extra={"via": "miniapp"})
    s.add(o)
    await s.commit()
    await T.notify_owner(t, o)
    return {"ok": True, "id": o.id, "card": t.cfg.get("card", ""), "contact": t.cfg.get("contact", "")}
