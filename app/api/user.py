from datetime import datetime
from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select, func
from ..db import get_s
from ..models import *
from .. import services as S, config as C, security
from ..botfactory import get_main

router = APIRouter()

async def auth(x_init_data: str = Header("")):
    u = security.verify_init(x_init_data, C.BOT_TOKEN)
    if not u:
        raise HTTPException(401, "Avtorizatsiya xato")
    return u

async def me_dep(tg=Depends(auth), s=Depends(get_s)):
    name = (tg.get("first_name", "") + " " + tg.get("last_name", "")).strip()
    u = await S.ensure_user(s, tg["id"], name, tg.get("username"))
    if u.banned:
        raise HTTPException(403, "Siz bloklangansiz")
    await s.commit()
    return u

async def own_bot(s, u, bid):
    t = await s.get(TBot, bid)
    if not t or t.owner_id != u.id:
        raise HTTPException(404, "Bot topilmadi")
    return t

def bot_dict(t, price=None):
    return {"id": t.id, "type": t.type, "type_name": C.TYPES[t.type]["name"], "emoji": C.TYPES[t.type]["emoji"], "username": t.username, "name": t.name,
            "status": t.status, "expires": t.expires.isoformat(), "days_left": S.days_left(t), "paid_once": t.paid_once,
            "price": price, "welcome": t.cfg.get("welcome", ""), "image": t.cfg.get("image") if str(t.cfg.get("image", "")).startswith("http") else "",
            "sub_channel": t.sub_channel, "promo_channel": t.promo_channel, "order_channel": t.order_channel}

@router.get("/me")
async def me(u=Depends(me_dep), s=Depends(get_s)):
    mb = await get_main().get_me()
    return {"id": u.id, "name": u.name, "balance": u.balance, "earn": u.earn, "is_admin": await S.is_admin(s, u.id),
            "ref_link": f"https://t.me/{mb.username}?start=ref{u.id}"}

@router.get("/config")
async def config(u=Depends(me_dep), s=Depends(get_s)):
    pr = await S.prices(s)
    return {"types": [{"key": k, **{x: v[x] for x in ("name", "emoji", "desc")}, "price": pr[k]} for k, v in C.TYPES.items()],
            "trial_days": C.TRIAL_DAYS, "card": C.CARD, "commission": await S.commission_pct(s), "min": C.PRICE_MIN, "max": C.PRICE_MAX}

@router.get("/bots")
async def bots(u=Depends(me_dep), s=Depends(get_s)):
    bs = (await s.execute(select(TBot).where(TBot.owner_id == u.id).order_by(TBot.id.desc()))).scalars().all()
    pr = await S.prices(s)
    out = []
    for t in bs:
        d = bot_dict(t, pr[t.type])
        d["users"] = (await s.execute(select(func.count()).select_from(BUser).where(BUser.bot_id == t.id))).scalar()
        out.append(d)
    return out

class NewBot(BaseModel):
    type: str
    token: str = Field(min_length=20, max_length=100)
    name: str = Field("", max_length=60)
    welcome: str = Field("", max_length=1000)

@router.post("/bots")
async def new_bot(b: NewBot, u=Depends(me_dep), s=Depends(get_s)):
    try:
        t = await S.create_bot(s, u.id, b.type, b.token, b.name, b.welcome)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return bot_dict(t)

class UpdBot(BaseModel):
    name: str | None = Field(None, max_length=60)
    welcome: str | None = Field(None, max_length=1000)
    image: str | None = Field(None, max_length=500)
    sub_channel: str | None = None
    promo_channel: str | None = None
    order_channel: str | None = None

@router.post("/bots/{bid}/update")
async def upd_bot(bid: int, b: UpdBot, u=Depends(me_dep), s=Depends(get_s)):
    t = await own_bot(s, u, bid)
    cfg = dict(t.cfg)
    if b.name is not None:
        t.name = cfg["title"] = b.name
    if b.welcome is not None:
        cfg["welcome"] = b.welcome
    if b.image is not None:
        if b.image and not b.image.startswith("https://"):
            raise HTTPException(400, "Rasm havolasi https:// bilan boshlanishi kerak")
        cfg["image"] = b.image
    t.cfg = cfg
    await s.commit()
    for k, f in (("sub", b.sub_channel), ("promo", b.promo_channel), ("orders", b.order_channel)):
        if f is not None:
            try:
                await S.set_channel(s, t, k, f.strip())
            except ValueError as e:
                raise HTTPException(400, str(e))
    return bot_dict(t)

@router.post("/bots/{bid}/toggle")
async def toggle(bid: int, u=Depends(me_dep), s=Depends(get_s)):
    t = await own_bot(s, u, bid)
    if t.status == "blocked":
        raise HTTPException(403, "Bot admin tomonidan bloklangan")
    if t.status == "expired" or t.expires <= datetime.utcnow():
        raise HTTPException(400, "Muddati tugagan. Avval to'lov qiling")
    if t.status == "active":
        t.status = "paused"
        await S.del_hook(t)
    else:
        t.status = "active"
        await S.set_hook(t)
    await s.commit()
    return bot_dict(t)

class PayReq(BaseModel):
    method: str = "wallet"
    promo: str = ""

@router.post("/bots/{bid}/pay")
async def pay(bid: int, r: PayReq, u=Depends(me_dep), s=Depends(get_s)):
    t = await own_bot(s, u, bid)
    if t.status == "blocked":
        raise HTTPException(403, "Bot bloklangan")
    try:
        if r.method == "wallet":
            p = await S.pay_from_wallet(s, u, t, r.promo)
            return {"ok": True, "id": p.id, "amount": p.amount, "message": "To'landi. Obuna uzaytirildi"}
        price = await S.price_of(s, t.type)
        pr = None
        if r.promo:
            pr, err = await S.check_promo(s, None, r.promo, u.id)
            if err:
                raise ValueError(err)
        amount = price - S.discount(pr, price)
        p = Payment(user_id=u.id, bot_id=t.id, kind="sub", method="card", amount=amount, note=f"promo:{pr.code}" if pr else "")
        s.add(p)
        if pr:
            s.add(PromoUse(promo_id=pr.id, user_id=u.id)); pr.used += 1
        await s.commit()
        return {"ok": True, "id": p.id, "amount": amount, "message": f"Kartaga {amount:,} so'm o'tkazing: {C.CARD}. Izohga #{p.id} yozing. Admin tasdiqlagach obuna uzayadi."}
    except ValueError as e:
        raise HTTPException(400, str(e))

class TopUp(BaseModel):
    amount: int = Field(ge=1000, le=50_000_000)

@router.post("/wallet/topup")
async def topup(r: TopUp, u=Depends(me_dep), s=Depends(get_s)):
    p = Payment(user_id=u.id, kind="topup", method="card", amount=r.amount)
    s.add(p); await s.commit()
    return {"ok": True, "id": p.id, "message": f"Kartaga {r.amount:,} so'm o'tkazing: {C.CARD}. Izohga #{p.id} yozing. Admin tasdiqlagach hamyon to'ldiriladi."}

@router.get("/payments")
async def payments(bot_id: int | None = None, u=Depends(me_dep), s=Depends(get_s)):
    q = select(Payment).where(Payment.user_id == u.id)
    if bot_id:
        q = q.where(Payment.bot_id == bot_id)
    ps = (await s.execute(q.order_by(Payment.id.desc()).limit(50))).scalars().all()
    return [{"id": p.id, "kind": p.kind, "bot_id": p.bot_id, "amount": p.amount, "status": p.status, "method": p.method, "created": p.created.isoformat()} for p in ps]

@router.get("/referrals")
async def referrals(u=Depends(me_dep), s=Depends(get_s)):
    refs = (await s.execute(select(User).where(User.ref_by == u.id))).scalars().all()
    ids = [r.id for r in refs] or [0]
    active = (await s.execute(select(func.count(func.distinct(TBot.owner_id))).where(TBot.owner_id.in_(ids)))).scalar()
    paid = (await s.execute(select(func.count(func.distinct(Payment.user_id))).where(Payment.user_id.in_(ids), Payment.kind == "sub", Payment.status == "approved"))).scalar()
    cms = (await s.execute(select(Commission).where(Commission.referrer_id == u.id).order_by(Commission.id.desc()).limit(50))).scalars().all()
    return {"total": len(refs), "active": active, "paid": paid, "earn": u.earn, "pct": await S.commission_pct(s),
            "history": [{"id": c.id, "amount": c.amount, "status": c.status, "created": c.created.isoformat()} for c in cms]}

class WD(BaseModel):
    amount: int = Field(ge=1000)
    card: str = Field(min_length=8, max_length=100)

@router.post("/withdraw")
async def withdraw(r: WD, u=Depends(me_dep), s=Depends(get_s)):
    s_row = await s.get(User, u.id, with_for_update=True)
    if r.amount > s_row.earn:
        raise HTTPException(400, "Yechish uchun referal daromadingiz yetarli emas")
    s_row.earn -= r.amount
    w = Withdraw(user_id=u.id, amount=r.amount, card=r.card)
    s.add(w); await s.commit()
    return {"ok": True, "id": w.id}

@router.get("/withdrawals")
async def withdrawals(u=Depends(me_dep), s=Depends(get_s)):
    ws = (await s.execute(select(Withdraw).where(Withdraw.user_id == u.id).order_by(Withdraw.id.desc()).limit(30))).scalars().all()
    return [{"id": w.id, "amount": w.amount, "status": w.status, "created": w.created.isoformat()} for w in ws]

@router.get("/orders")
async def orders(u=Depends(me_dep), s=Depends(get_s)):
    ids = (await s.execute(select(TBot.id).where(TBot.owner_id == u.id))).scalars().all() or [0]
    os_ = (await s.execute(select(Order).where(Order.bot_id.in_(ids), Order.kind != "topup").order_by(Order.id.desc()).limit(100))).scalars().all()
    return [{"id": o.id, "bot_id": o.bot_id, "title": o.title, "amount": o.amount, "status": o.status, "kind": o.kind, "user_id": o.user_id, "created": o.created.isoformat()} for o in os_]
