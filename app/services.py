import logging, secrets, html
from datetime import datetime, timedelta
from sqlalchemy import select, func, delete
from .models import *
from . import config as C
from .security import enc, sha
from .botfactory import tenant_bot, notify, drop, make

log = logging.getLogger("svc")
esc = lambda x: html.escape(str(x if x is not None else ""))

# ---------- sozlamalar ----------
async def get_setting(s, key, default=None):
    r = await s.get(Setting, key)
    return r.value if r else default

async def set_setting(s, key, val):
    r = await s.get(Setting, key)
    if r:
        r.value = str(val)
    else:
        s.add(Setting(key=key, value=str(val)))

async def price_of(s, t):
    return int(await get_setting(s, f"price_{t}", C.TYPES[t]["price"]))

async def prices(s):
    return {t: await price_of(s, t) for t in C.TYPES}

async def commission_pct(s):
    return float(await get_setting(s, "commission", "10"))

# ---------- adminlar ----------
async def admin_perms(s, uid):
    if uid in C.ADMIN_IDS:
        return ["all"]
    a = await s.get(AdminUser, uid)
    return list(a.perms) if a else None

async def is_admin(s, uid):
    return (await admin_perms(s, uid)) is not None

# ---------- foydalanuvchi ----------
async def ensure_user(s, uid, name="", username=None, ref=None):
    u = await s.get(User, uid)
    if not u:
        u = User(id=uid, name=name or "", username=username)
        if ref and ref != uid and await s.get(User, ref):
            u.ref_by = ref
        s.add(u)
        await s.flush()
    else:
        if name:
            u.name = name
        u.username = username
    return u

# ---------- bot holati ----------
def runnable(t: TBot):
    return t.status == "active" and t.expires > datetime.utcnow()

def days_left(t: TBot):
    return max(0, (t.expires - datetime.utcnow()).days)

# ---------- promo-kod ----------
async def check_promo(s, bot_id, code, uid):
    code = (code or "").strip().upper()
    q = select(Promo).where(Promo.code == code, Promo.active == True)
    q = q.where(Promo.bot_id.is_(None) if bot_id is None else Promo.bot_id == bot_id)
    p = (await s.execute(q)).scalars().first()
    if not p:
        return None, "Promo-kod topilmadi"
    if p.expires and p.expires < datetime.utcnow():
        return None, "Promo-kod muddati tugagan"
    if p.max_uses and p.used >= p.max_uses:
        return None, "Promo-kod limiti tugagan"
    n = (await s.execute(select(func.count()).select_from(PromoUse).where(PromoUse.promo_id == p.id, PromoUse.user_id == uid))).scalar()
    if p.per_user and n >= p.per_user:
        return None, "Siz bu promo-koddan foydalanib bo'lgansiz"
    return p, None

def discount(p, amount):
    if not p:
        return 0
    d = int(amount * p.value / 100) if p.kind == "percent" else int(p.value) if p.kind == "fixed" else 0
    return max(0, min(d, amount))

async def promo_stats(s, pid):
    return (await s.execute(select(func.count()).select_from(PromoUse).where(PromoUse.promo_id == pid))).scalar()

# ---------- webhook ----------
async def set_hook(t: TBot):
    await tenant_bot(t).set_webhook(f"{C.BASE}/wh/{t.id}", secret_token=t.secret,
                                    allowed_updates=["message", "callback_query"])

async def del_hook(t: TBot):
    try:
        await tenant_bot(t).delete_webhook()
    except Exception as e:
        log.warning("del_hook %s: %s", t.id, type(e).__name__)

# ---------- bot yaratish ----------
async def create_bot(s, owner_id, type_, token, name="", welcome=""):
    if type_ not in C.TYPES:
        raise ValueError("Noto'g'ri bot turi")
    token = token.strip()
    h = sha(token)
    if (await s.execute(select(TBot).where(TBot.token_hash == h))).scalar_one_or_none():
        raise ValueError("Bu token allaqachon ulangan")
    try:
        tmp = make(token)
    except Exception:
        raise ValueError("Token formati noto'g'ri (masalan: 123456789:AAE...)")
    try:
        me = await tmp.get_me()
    except Exception:
        raise ValueError("Token noto'g'ri yoki BotFather'da bekor qilingan")
    finally:
        await tmp.session.close()
    now_ = datetime.utcnow()
    cfg = {"welcome": welcome.strip()[:1000], "title": name.strip()[:60] or me.full_name, "rate": 100, "daily": 5, "ref_bonus": 10, "ton_rate": 0}
    t = TBot(owner_id=owner_id, type=type_, token_enc=enc(token), token_hash=h, tg_id=me.id,
             username=me.username or "", name=cfg["title"], secret=secrets.token_hex(24),
             trial_start=now_, expires=now_ + timedelta(days=C.TRIAL_DAYS), cfg=cfg)
    s.add(t)
    await s.flush()
    for c in C.SEED_CATS.get(type_, []):
        s.add(Category(bot_id=t.id, title=c))
    await s.commit()
    try:
        await set_hook(t)
    except Exception as e:
        log.error("webhook xato: %s", type(e).__name__)
        await delete_bot(s, t)
        raise ValueError("Webhook o'rnatilmadi. WEBHOOK_BASE_URL ni tekshiring")
    try:
        await tenant_bot(t).set_my_name(cfg["title"])
    except Exception:
        pass
    return t

async def delete_bot(s, t: TBot):
    await del_hook(t)
    await drop(t.id)
    for m in TENANT_TABLES:
        await s.execute(delete(m).where(m.bot_id == t.id))
    await s.execute(delete(Promo).where(Promo.bot_id == t.id))
    await s.delete(t)
    await s.commit()

# ---------- kanallar ----------
CH = {"sub": "sub_channel", "promo": "promo_channel", "orders": "order_channel"}

async def set_channel(s, t: TBot, which: str, value: str, link: str = ""):
    """value: @username yoki -100... ; bot kanalda admin bo'lishi shart."""
    if which not in CH:
        raise ValueError("Noto'g'ri kanal turi")
    attr = CH[which]
    if not value:
        setattr(t, attr, None)
        await s.commit()
        return None
    b = tenant_bot(t)
    try:
        chat = await b.get_chat(value)
        me = await b.get_me()
        m = await b.get_chat_member(chat.id, me.id)
    except Exception:
        raise ValueError("Kanal topilmadi yoki bot kanalga qo'shilmagan")
    if m.status not in ("administrator", "creator"):
        raise ValueError("Bot kanalda admin emas. Avval botni kanalga admin qiling")
    cid = str(chat.id)
    for k, a in CH.items():
        if k != which and getattr(t, a) == cid:
            raise ValueError("Bu kanal boshqa vazifaga biriktirilgan. 3 ta kanal bir-biridan alohida bo'lishi shart")
    setattr(t, attr, cid)
    if which == "sub":
        cfg = dict(t.cfg)
        cfg["sub_link"] = link or (f"https://t.me/{chat.username}" if chat.username else (chat.invite_link or ""))
        t.cfg = cfg
    await s.commit()
    return chat.title

async def channel_send(t: TBot, which: str, text: str, markup=None):
    """Faqat 'promo' va 'orders' kanallariga yuboradi. Majburiy obuna kanaliga hech qachon yubormaydi."""
    if which not in ("promo", "orders"):
        return None
    chan = t.promo_channel if which == "promo" else t.order_channel
    if not chan or chan == t.sub_channel:
        return None
    try:
        m = await tenant_bot(t).send_message(chan, text, reply_markup=markup)
        return m.message_id
    except Exception as e:
        log.warning("kanal xabari yuborilmadi bot=%s: %s", t.id, type(e).__name__)
        return None

# ---------- to'lov va komissiya ----------
async def extend_bot(s, t: TBot, months=1):
    base = max(t.expires, datetime.utcnow())
    t.expires = base + timedelta(days=30 * months)
    t.paid_once = True
    t.warn1 = t.warn2 = False
    was = t.status
    if t.status in ("expired",):
        t.status = "active"
    if was == "expired" and t.status == "active":
        try:
            await set_hook(t)
        except Exception as e:
            log.warning("restart hook: %s", type(e).__name__)

async def approve_payment(s, p: Payment):
    if p.status != "pending":
        raise ValueError("To'lov allaqachon ko'rib chiqilgan")
    p.status = "approved"
    p.decided = datetime.utcnow()
    u = await s.get(User, p.user_id)
    if p.kind == "topup":
        u.balance += p.amount
    else:
        t = await s.get(TBot, p.bot_id)
        if t:
            await extend_bot(s, t, p.months)
        await pay_commission(s, p, u)
    await s.commit()
    await notify(p.user_id, f"✅ To'lov #{p.id} tasdiqlandi: {p.amount:,} so'm")

async def pay_commission(s, p: Payment, payer: User):
    if not payer.ref_by or payer.ref_by == payer.id or p.amount <= 0:
        return
    if (await s.execute(select(Commission).where(Commission.payment_id == p.id))).scalar_one_or_none():
        return
    ref = await s.get(User, payer.ref_by)
    if not ref or ref.banned:
        return
    amt = int(p.amount * await commission_pct(s) / 100)
    if amt <= 0:
        return
    ref.earn += amt
    s.add(Commission(referrer_id=ref.id, payer_id=payer.id, payment_id=p.id, amount=amt))
    await notify(ref.id, f"💰 Referalingiz to'lov qildi. Komissiya: +{amt:,} so'm")

async def reject_payment(s, p: Payment):
    if p.status != "pending":
        raise ValueError("To'lov allaqachon ko'rib chiqilgan")
    p.status = "rejected"
    p.decided = datetime.utcnow()
    await s.commit()
    await notify(p.user_id, f"❌ To'lov #{p.id} rad etildi.")

async def refund_payment(s, p: Payment):
    """To'lov qaytarilsa komissiya bekor qilinadi."""
    if p.status != "approved":
        raise ValueError("Faqat tasdiqlangan to'lovni qaytarish mumkin")
    p.status = "refunded"
    p.decided = datetime.utcnow()
    u = await s.get(User, p.user_id)
    if p.kind == "topup":
        u.balance -= p.amount
    else:
        t = await s.get(TBot, p.bot_id)
        if t:
            t.expires = t.expires - timedelta(days=30 * p.months)
        if p.method == "wallet":
            u.balance += p.amount
    cm = (await s.execute(select(Commission).where(Commission.payment_id == p.id, Commission.status == "active"))).scalar_one_or_none()
    if cm:
        cm.status = "canceled"
        ref = await s.get(User, cm.referrer_id)
        if ref:
            ref.earn -= cm.amount
    await s.commit()

async def pay_from_wallet(s, u: User, t: TBot, promo_code=""):
    price = await price_of(s, t.type)
    p = None
    if promo_code:
        p, err = await check_promo(s, None, promo_code, u.id)
        if err:
            raise ValueError(err)
    amount = price - discount(p, price)
    amount = max(amount, 0)
    if u.balance + u.earn < amount:
        raise ValueError("Hamyonda mablag' yetarli emas")
    from_bal = min(u.balance, amount)
    u.balance -= from_bal
    u.earn -= amount - from_bal
    pay = Payment(user_id=u.id, bot_id=t.id, kind="sub", method="wallet", amount=amount, status="pending", note=f"promo:{p.code}" if p else "")
    s.add(pay)
    await s.flush()
    if p:
        s.add(PromoUse(promo_id=p.id, user_id=u.id))
        p.used += 1
    # server tomonida avtomatik tasdiq (mablag' hamyondan yechildi)
    pay.status = "approved"
    pay.decided = datetime.utcnow()
    await extend_bot(s, t, 1)
    await pay_commission(s, pay, u)
    await s.commit()
    return pay
