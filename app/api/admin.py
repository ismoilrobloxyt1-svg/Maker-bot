import asyncio, logging
from datetime import datetime, timedelta
from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select, func, or_
from ..db import get_s, SessionLocal
from ..models import *
from .. import services as S, config as C, security
from ..botfactory import get_main, notify

router = APIRouter()
log = logging.getLogger("admin")

async def admin_auth(x_init_data: str = Header(""), s=Depends(get_s)):
    tg = security.verify_init(x_init_data, C.BOT_TOKEN)
    if not tg:
        raise HTTPException(401, "Avtorizatsiya xato")
    perms = await S.admin_perms(s, tg["id"])
    if perms is None:
        raise HTTPException(404, "Not found")
    return {"id": tg["id"], "perms": perms}

def need(section):
    async def dep(a=Depends(admin_auth)):
        if "all" not in a["perms"] and section not in a["perms"]:
            raise HTTPException(403, "Ruxsat yo'q")
        return a
    return dep

iso = lambda d: d.isoformat() if d else None

@router.get("/whoami")
async def whoami(a=Depends(admin_auth)):
    return {"id": a["id"], "perms": a["perms"], "sections": C.PERM_SECTIONS, "super": a["id"] in C.ADMIN_IDS}

@router.get("/dashboard")
async def dashboard(a=Depends(need("dashboard")), s=Depends(get_s)):
    cnt = lambda M, *w: s.execute(select(func.count()).select_from(M).where(*w))
    now = datetime.utcnow()
    rev = lambda since=None: s.execute(select(func.coalesce(func.sum(Payment.amount), 0)).where(Payment.kind == "sub", Payment.status == "approved", *([Payment.decided >= since] if since else [])))
    by = {}
    for t, n in (await s.execute(select(TBot.type, func.count()).group_by(TBot.type))).all():
        by[t] = n
    return {"users": (await cnt(User)).scalar(), "bots": (await cnt(TBot)).scalar(), "active_bots": (await cnt(TBot, TBot.status == "active")).scalar(),
            "revenue_total": (await rev()).scalar(), "revenue_today": (await rev(now.replace(hour=0, minute=0, second=0, microsecond=0))).scalar(),
            "revenue_month": (await rev(now.replace(day=1, hour=0, minute=0, second=0, microsecond=0))).scalar(),
            "pending_payments": (await cnt(Payment, Payment.status == "pending")).scalar(), "pending_withdraws": (await cnt(Withdraw, Withdraw.status == "pending")).scalar(),
            "by_type": [{"type": C.TYPES[k]["name"], "count": v} for k, v in by.items()]}

@router.get("/stats")
async def stats(a=Depends(need("stats")), s=Depends(get_s)):
    since = datetime.utcnow() - timedelta(days=365)
    ps = (await s.execute(select(Payment).where(Payment.kind == "sub", Payment.status == "approved", Payment.decided >= since))).scalars().all()
    us = (await s.execute(select(User.created).where(User.created >= since))).scalars().all()
    daily, monthly, newu = {}, {}, {}
    for p in ps:
        d = p.decided.strftime("%Y-%m-%d"); m = p.decided.strftime("%Y-%m")
        daily[d] = daily.get(d, 0) + p.amount; monthly[m] = monthly.get(m, 0) + p.amount
    for c in us:
        newu[c.strftime("%Y-%m-%d")] = newu.get(c.strftime("%Y-%m-%d"), 0) + 1
    ds = sorted(daily.items())[-30:]
    return {"daily": [{"d": k, "v": v} for k, v in ds], "monthly": [{"d": k, "v": v} for k, v in sorted(monthly.items())[-12:]],
            "new_users": [{"d": k, "v": v} for k, v in sorted(newu.items())[-30:]]}

# ---------- botlar ----------
@router.get("/bots")
async def bots(q: str = "", a=Depends(need("bots")), s=Depends(get_s)):
    qq = select(TBot).order_by(TBot.id.desc()).limit(200)
    if q:
        qq = select(TBot).where(or_(TBot.username.ilike(f"%{q}%"), TBot.owner_id == (int(q) if q.isdigit() else -1))).order_by(TBot.id.desc()).limit(200)
    out = []
    for t in (await s.execute(qq)).scalars().all():
        n = (await s.execute(select(func.count()).select_from(BUser).where(BUser.bot_id == t.id))).scalar()
        out.append({"id": t.id, "owner": t.owner_id, "type": C.TYPES[t.type]["name"], "username": t.username, "status": t.status, "expires": iso(t.expires),
                    "days_left": S.days_left(t), "paid_once": t.paid_once, "users": n, "sub_channel": t.sub_channel, "promo_channel": t.promo_channel, "order_channel": t.order_channel})
    return out

class Act(BaseModel):
    action: str
    days: int = 0

@router.post("/bots/{bid}/act")
async def bot_act(bid: int, r: Act, a=Depends(need("bots")), s=Depends(get_s)):
    t = await s.get(TBot, bid)
    if not t:
        raise HTTPException(404, "Topilmadi")
    if r.action == "block":
        t.status = "blocked"; await s.commit(); await S.del_hook(t)
    elif r.action in ("unblock", "start"):
        if t.expires <= datetime.utcnow():
            t.expires = datetime.utcnow() + timedelta(days=1)
        t.status = "active"; await s.commit(); await S.set_hook(t)
    elif r.action == "stop":
        t.status = "paused"; await s.commit(); await S.del_hook(t)
    elif r.action == "extend" and 0 < r.days <= 365:
        t.expires = max(t.expires, datetime.utcnow()) + timedelta(days=r.days)
        t.warn1 = t.warn2 = False
        if t.status == "expired":
            t.status = "active"; await s.commit(); await S.set_hook(t)
        await s.commit()
    elif r.action == "delete":
        await S.delete_bot(s, t)
    else:
        raise HTTPException(400, "Noto'g'ri amal")
    return {"ok": True}

# ---------- foydalanuvchilar ----------
@router.get("/users")
async def users(q: str = "", a=Depends(need("users")), s=Depends(get_s)):
    qq = select(User).order_by(User.created.desc()).limit(100)
    if q:
        qq = select(User).where(or_(User.id == (int(q) if q.isdigit() else -1), User.username.ilike(f"%{q.lstrip('@')}%"), User.name.ilike(f"%{q}%"))).limit(100)
    out = []
    for u in (await s.execute(qq)).scalars().all():
        n = (await s.execute(select(func.count()).select_from(TBot).where(TBot.owner_id == u.id))).scalar()
        out.append({"id": u.id, "name": u.name, "username": u.username, "balance": u.balance, "earn": u.earn, "banned": u.banned, "bots": n, "ref_by": u.ref_by, "created": iso(u.created)})
    return out

class UAct(BaseModel):
    action: str
    amount: int = 0

@router.post("/users/{uid}/act")
async def user_act(uid: int, r: UAct, a=Depends(need("users")), s=Depends(get_s)):
    u = await s.get(User, uid, with_for_update=True)
    if not u:
        raise HTTPException(404, "Topilmadi")
    if r.action == "ban":
        if uid in C.ADMIN_IDS:
            raise HTTPException(400, "Super adminni bloklab bo'lmaydi")
        u.banned = True
    elif r.action == "unban":
        u.banned = False
    elif r.action == "balance":
        u.balance += r.amount
    elif r.action == "earn":
        u.earn += r.amount
    else:
        raise HTTPException(400, "Noto'g'ri amal")
    await s.commit()
    return {"ok": True, "balance": u.balance, "earn": u.earn}

# ---------- to'lovlar ----------
@router.get("/payments")
async def payments(status: str = "", a=Depends(need("payments")), s=Depends(get_s)):
    q = select(Payment).order_by(Payment.id.desc()).limit(200)
    if status:
        q = select(Payment).where(Payment.status == status).order_by(Payment.id.desc()).limit(200)
    return [{"id": p.id, "user": p.user_id, "bot_id": p.bot_id, "kind": p.kind, "method": p.method, "amount": p.amount, "status": p.status, "note": p.note, "created": iso(p.created)}
            for p in (await s.execute(q)).scalars().all()]

@router.post("/payments/{pid}/{act}")
async def pay_act(pid: int, act: str, a=Depends(need("payments")), s=Depends(get_s)):
    p = await s.get(Payment, pid, with_for_update=True)
    if not p:
        raise HTTPException(404, "Topilmadi")
    try:
        if act == "approve":
            await S.approve_payment(s, p)
        elif act == "reject":
            await S.reject_payment(s, p)
        elif act == "refund":
            await S.refund_payment(s, p)
        else:
            raise HTTPException(400, "Noto'g'ri amal")
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}

# ---------- pul yechish ----------
@router.get("/withdrawals")
async def withdrawals(a=Depends(need("withdrawals")), s=Depends(get_s)):
    ws = (await s.execute(select(Withdraw).order_by(Withdraw.id.desc()).limit(200))).scalars().all()
    return [{"id": w.id, "user": w.user_id, "amount": w.amount, "card": w.card, "status": w.status, "created": iso(w.created)} for w in ws]

@router.post("/withdrawals/{wid}/{act}")
async def wd_act(wid: int, act: str, a=Depends(need("withdrawals")), s=Depends(get_s)):
    w = await s.get(Withdraw, wid, with_for_update=True)
    if not w or w.status != "pending":
        raise HTTPException(400, "So'rov topilmadi yoki ko'rib chiqilgan")
    if act == "approve":
        w.status = "approved"
        await notify(w.user_id, f"✅ Pul yechish #{w.id} tasdiqlandi: {w.amount:,} so'm")
    elif act == "reject":
        w.status = "rejected"
        u = await s.get(User, w.user_id)
        u.earn += w.amount
        await notify(w.user_id, f"❌ Pul yechish #{w.id} rad etildi, mablag' qaytarildi.")
    else:
        raise HTTPException(400, "Noto'g'ri amal")
    await s.commit()
    return {"ok": True}

@router.get("/commissions")
async def commissions(a=Depends(need("withdrawals")), s=Depends(get_s)):
    cs = (await s.execute(select(Commission).order_by(Commission.id.desc()).limit(200))).scalars().all()
    return [{"id": c.id, "referrer": c.referrer_id, "payer": c.payer_id, "payment": c.payment_id, "amount": c.amount, "status": c.status, "created": iso(c.created)} for c in cs]

class Comm(BaseModel):
    pct: float = Field(ge=0, le=90)

@router.post("/commission")
async def set_comm(r: Comm, a=Depends(need("withdrawals")), s=Depends(get_s)):
    await S.set_setting(s, "commission", r.pct); await s.commit()
    return {"ok": True}

# ---------- buyurtmalar ----------
@router.get("/orders")
async def orders(bot_id: int = 0, a=Depends(need("orders")), s=Depends(get_s)):
    q = select(Order, TBot.username).join(TBot, TBot.id == Order.bot_id).where(Order.kind != "topup").order_by(Order.id.desc()).limit(200)
    if bot_id:
        q = q.where(Order.bot_id == bot_id)
    return [{"id": o.id, "bot": f"@{u}", "user": o.user_id, "title": o.title, "amount": o.amount, "status": o.status, "kind": o.kind, "created": iso(o.created)} for o, u in (await s.execute(q)).all()]

# ---------- platforma promo-kodlari ----------
@router.get("/promos")
async def promos(a=Depends(need("promos")), s=Depends(get_s)):
    ps = (await s.execute(select(Promo).where(Promo.bot_id.is_(None)).order_by(Promo.id.desc()))).scalars().all()
    return [{"id": p.id, "code": p.code, "kind": p.kind, "value": p.value, "used": p.used, "max_uses": p.max_uses, "per_user": p.per_user, "active": p.active, "expires": iso(p.expires)} for p in ps]

class NewPromo(BaseModel):
    code: str = Field(min_length=3, max_length=40)
    kind: str
    value: int = Field(gt=0)
    max_uses: int = 0
    per_user: int = 1
    days: int = 0

@router.post("/promos")
async def new_promo(r: NewPromo, a=Depends(need("promos")), s=Depends(get_s)):
    if r.kind not in ("percent", "fixed"):
        raise HTTPException(400, "Tur: percent yoki fixed")
    if r.kind == "percent" and r.value > 100:
        raise HTTPException(400, "Foiz 100 dan oshmasin")
    code = r.code.strip().upper()
    if (await s.execute(select(Promo).where(Promo.bot_id.is_(None), Promo.code == code))).scalars().first():
        raise HTTPException(400, "Bunday kod bor")
    p = Promo(code=code, kind=r.kind, value=r.value, max_uses=r.max_uses, per_user=r.per_user or 1, expires=datetime.utcnow() + timedelta(days=r.days) if r.days else None)
    s.add(p); await s.commit()
    ch = await S.get_setting(s, "ch_promo")
    if ch:  # faqat promo-kanalga
        try:
            await get_main().send_message(ch, f"🎟 <b>Yangi promo-kod!</b>\nKod: <code>{p.code}</code>\nChegirma: {'-%d%%' % p.value if p.kind == 'percent' else '-%s so`m' % format(p.value, ',')}")
        except Exception as e:
            log.warning("promo kanal: %s", type(e).__name__)
    return {"ok": True}

@router.post("/promos/{pid}/toggle")
async def promo_toggle(pid: int, a=Depends(need("promos")), s=Depends(get_s)):
    p = await s.get(Promo, pid)
    if not p or p.bot_id is not None:
        raise HTTPException(404, "Topilmadi")
    p.active = not p.active; await s.commit()
    return {"ok": True}

# ---------- kanallar ----------
KEYS = {"ch_sub": "Majburiy obuna kanali", "ch_promo": "Promo-kod kanali", "ch_orders": "To'lovlar/buyurtmalar kanali"}

@router.get("/channels")
async def channels(a=Depends(need("channels")), s=Depends(get_s)):
    return {k: await S.get_setting(s, k, "") for k in KEYS} | {"ch_sub_link": await S.get_setting(s, "ch_sub_link", "")}

class Chan(BaseModel):
    key: str
    value: str = ""
    link: str = ""

@router.post("/channels")
async def set_chan(r: Chan, a=Depends(need("channels")), s=Depends(get_s)):
    if r.key not in KEYS:
        raise HTTPException(400, "Noto'g'ri kalit")
    val = r.value.strip()
    if val:
        try:
            chat = await get_main().get_chat(val)
            me = await get_main().get_me()
            m = await get_main().get_chat_member(chat.id, me.id)
        except Exception:
            raise HTTPException(400, "Kanal topilmadi yoki bot unga qo'shilmagan")
        if m.status not in ("administrator", "creator"):
            raise HTTPException(400, "Bot kanalda admin emas")
        val = str(chat.id)
        for k in KEYS:
            if k != r.key and await S.get_setting(s, k) == val:
                raise HTTPException(400, "Kanallar bir-biridan alohida bo'lishi shart")
        if r.key == "ch_sub":
            await S.set_setting(s, "ch_sub_link", r.link or (f"https://t.me/{chat.username}" if chat.username else chat.invite_link or ""))
    await S.set_setting(s, r.key, val)
    await s.commit()
    return {"ok": True}

# ---------- reklama ----------
class BC(BaseModel):
    text: str = Field(min_length=1, max_length=3500)
    target: str = "users"  # users | owners

@router.post("/broadcast")
async def broadcast(r: BC, a=Depends(need("broadcast")), s=Depends(get_s)):
    q = select(User.id).where(User.banned == False)
    if r.target == "owners":
        q = q.where(User.id.in_(select(TBot.owner_id)))
    ids = (await s.execute(q)).scalars().all()
    async def run():
        ok = 0
        for uid in ids:
            if await notify(uid, r.text):
                ok += 1
            await asyncio.sleep(0.05)
        await notify(a["id"], f"📣 Reklama yuborildi: {ok}/{len(ids)}")
    asyncio.create_task(run())
    return {"ok": True, "queued": len(ids)}

# ---------- tarif va narxlar ----------
@router.get("/prices")
async def get_prices(a=Depends(need("prices")), s=Depends(get_s)):
    return {"prices": await S.prices(s), "names": {k: v["name"] for k, v in C.TYPES.items()}, "min": C.PRICE_MIN, "max": C.PRICE_MAX}

class Price(BaseModel):
    type: str
    price: int

@router.post("/prices")
async def set_price(r: Price, a=Depends(need("prices")), s=Depends(get_s)):
    if r.type not in C.TYPES or not (C.PRICE_MIN <= r.price <= C.PRICE_MAX):
        raise HTTPException(400, f"Narx {C.PRICE_MIN:,} — {C.PRICE_MAX:,} so'm oralig'ida bo'lishi kerak")
    await S.set_setting(s, f"price_{r.type}", r.price); await s.commit()
    return {"ok": True}

# ---------- adminlar ----------
@router.get("/admins")
async def admins(a=Depends(need("admins")), s=Depends(get_s)):
    rows = (await s.execute(select(AdminUser))).scalars().all()
    return [{"id": i, "perms": ["all"], "super": True} for i in sorted(C.ADMIN_IDS)] + [{"id": r.id, "perms": r.perms, "super": False} for r in rows]

class AdminIn(BaseModel):
    id: int
    perms: list[str]

@router.post("/admins")
async def add_admin(r: AdminIn, a=Depends(need("admins")), s=Depends(get_s)):
    if a["id"] not in C.ADMIN_IDS:
        raise HTTPException(403, "Faqat super admin adminlarni boshqaradi")
    if r.id in C.ADMIN_IDS:
        raise HTTPException(400, "Bu super admin")
    perms = [p for p in r.perms if p in C.PERM_SECTIONS and p != "admins"]
    if not perms:
        raise HTTPException(400, "Kamida bitta huquq tanlang")
    row = await s.get(AdminUser, r.id)
    if row:
        row.perms = perms
    else:
        s.add(AdminUser(id=r.id, perms=perms))
    await s.commit()
    return {"ok": True}

@router.delete("/admins/{uid}")
async def del_admin(uid: int, a=Depends(need("admins")), s=Depends(get_s)):
    if a["id"] not in C.ADMIN_IDS:
        raise HTTPException(403, "Faqat super admin")
    row = await s.get(AdminUser, uid)
    if row:
        await s.delete(row); await s.commit()
    return {"ok": True}
