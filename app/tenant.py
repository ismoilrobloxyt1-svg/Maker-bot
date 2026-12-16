"""Yaratilgan botlarning (tenant) oddiy Telegram chat logikasi. Hamma so'rov bot_id bilan cheklangan."""
import asyncio, math, random, logging
from datetime import datetime, timedelta, date
from aiogram import Router, F, BaseMiddleware
from aiogram.filters import Command, CommandStart, Filter
from aiogram.types import (Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton as IB,
                           ReplyKeyboardMarkup, KeyboardButton as KB, WebAppInfo)
from sqlalchemy import select, func
from .db import SessionLocal
from .models import *
from . import services as S, config as C
from .services import esc
from .botfactory import tenant_bot

log = logging.getLogger("tenant")
router = Router()
STATUS = {"new": "🆕 Yangi", "work": "⏳ Jarayonda", "done": "✅ Bajarildi", "canceled": "❌ Bekor qilindi"}

MENUS = {
    "contest": [["🎁 Konkurs", "👥 Referal"], ["📊 Qatnashchilar"]],
    "donate": [["🛒 Katalog", "💰 Balans"], ["📦 Buyurtmalarim", "🎟 Promo-kod"]],
    "stars": [["✅ Vazifalar", "📅 Kunlik bonus"], ["🏆 Reyting", "⭐ Almashtirish"], ["📜 Tarix", "👥 Referal"]],
    "smm": [["⭐ Stars olish", "🛍 Xizmatlar"], ["🎁 Gift/NFT", "💰 Balans"], ["📦 Buyurtmalarim", "🎟 Promo-kod"], ["🔑 Ijaralarim"]],
    "movie": [["🎬 Katalog", "🔍 Qidirish"], ["🆕 Yangi kinolar", "🎭 Janrlar"], ["❤️ Sevimlilar"]],
}

def kb(rows):
    return InlineKeyboardMarkup(inline_keyboard=rows)

def menu_kb(t, owner=False):
    rows = [[KB(text=x) for x in r] for r in MENUS[t.type]]
    btns = list(t.cfg.get("buttons", {}).keys())
    for i in range(0, len(btns), 2):
        rows.append([KB(text=x) for x in btns[i:i + 2]])
    if owner:
        rows.append([KB(text="🔧 Admin")])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)

def fmt(n):
    return f"{int(n):,}".replace(",", " ")

async def send_photo(m: Message, photo, text, markup=None):
    if photo:
        try:
            return await m.answer_photo(photo, caption=text[:1000], reply_markup=markup)
        except Exception:
            pass
    return await m.answer(text, reply_markup=markup)

def args(m: Message):
    p = (m.text or m.caption or "").split(maxsplit=1)
    return p[1].strip() if len(p) > 1 else ""

def parts(m: Message, n=0):
    a = [x.strip() for x in args(m).split("|")]
    return a + [""] * max(0, n - len(a))

def photo_id(m: Message):
    if m.photo:
        return m.photo[-1].file_id
    if m.reply_to_message and m.reply_to_message.photo:
        return m.reply_to_message.photo[-1].file_id
    return None

def num(x, d=0):
    try:
        return float(str(x).replace(" ", "").replace(",", "."))
    except Exception:
        return d

class IsOwner(Filter):
    async def __call__(self, event, owner=False):
        return bool(owner)

# ---------- middleware: tenant + majburiy obuna (har safar tekshiriladi) ----------
async def check_sub(bot, chan, uid):
    try:
        m = await bot.get_chat_member(chan, uid)
        return m.status in ("member", "administrator", "creator") or (m.status == "restricted" and getattr(m, "is_member", False)), None
    except Exception as e:
        return False, type(e).__name__

class TenantMW(BaseMiddleware):
    async def __call__(self, handler, event, data):
        u = data.get("event_from_user")
        tid = data.get("tenant_id")
        if not u or u.is_bot or tid is None:
            return
        async with SessionLocal() as s:
            t = await s.get(TBot, tid)
            if not t or not S.runnable(t):
                return
            bu = (await s.execute(select(BUser).where(BUser.bot_id == tid, BUser.tg_id == u.id))).scalar_one_or_none()
            new = False
            if not bu:
                bu = BUser(bot_id=tid, tg_id=u.id, name=u.full_name, username=u.username)
                s.add(bu)
                new = True
            else:
                bu.name, bu.username = u.full_name, u.username
            await s.commit()
        if bu.banned:
            return
        owner = u.id == t.owner_id or u.id in t.cfg.get("admins", [])
        data.update(t=t, bu_id=bu.id, new=new, owner=owner)
        if t.sub_channel and not owner:
            ok, err = await check_sub(data["bot"], t.sub_channel, u.id)
            is_chk = isinstance(event, CallbackQuery) and event.data == "chk"
            if not ok:
                if is_chk:
                    await event.answer("❌ Siz hali obuna bo'lmagansiz", show_alert=True)
                else:
                    if err:
                        await S.notify(t.owner_id, f"⚠️ @{t.username}: obunani tekshirib bo'lmadi ({err}). Bot kanalda admin ekanini tekshiring.")
                    msg = event.message if isinstance(event, CallbackQuery) else event
                    link = t.cfg.get("sub_link") or ""
                    rows = ([[IB(text="📢 Kanalga qo'shilish", url=link)]] if link.startswith("http") else []) + [[IB(text="✅ Obunani tekshirish", callback_data="chk")]]
                    await msg.answer("🔒 Botdan foydalanish uchun kanalga obuna bo'ling, so'ng tekshiring.", reply_markup=kb(rows))
                    if isinstance(event, CallbackQuery):
                        await event.answer()
                return
            if is_chk:
                await event.answer("✅ Tasdiqlandi")
                await event.message.answer("✅ Obuna tasdiqlandi!", reply_markup=menu_kb(t, owner))
                return
        return await handler(event, data)

router.message.outer_middleware(TenantMW())
router.callback_query.outer_middleware(TenantMW())

# ---------- /start ----------
@router.message(CommandStart())
async def start(m: Message, t, bu_id, new, owner, command):
    async with SessionLocal() as s:
        bu = await s.get(BUser, bu_id)
        a = command.args or ""
        if new and a.startswith("r") and a[1:].isdigit() and int(a[1:]) != m.from_user.id:
            ref = (await s.execute(select(BUser).where(BUser.bot_id == t.id, BUser.tg_id == int(a[1:])))).scalar_one_or_none()
            if ref:
                bu.ref_by = ref.tg_id
        bu.state = ""
        await s.commit()
    text = esc(t.cfg.get("welcome") or "👋 Xush kelibsiz, {name}!").replace("{name}", esc(m.from_user.full_name))
    await send_photo(m, t.cfg.get("image"), text, menu_kb(t, owner))

@router.message(F.text == "ℹ️ Ma'lumot")
async def info(m: Message, t):
    await m.answer(esc(t.cfg.get("welcome") or t.name))

@router.message(F.text.func(lambda x: bool(x)))
async def custom_btn(m: Message, t):
    txt = t.cfg.get("buttons", {}).get(m.text)
    if txt:
        await m.answer(esc(txt))
        return
    raise_skip()

def raise_skip():
    from aiogram.dispatcher.event.bases import SkipHandler
    raise SkipHandler()

# ---------- referal ----------
def ref_link(t, uid):
    return f"https://t.me/{t.username}?start=r{uid}"

@router.message(F.text == "👥 Referal")
async def referral(m: Message, t):
    async with SessionLocal() as s:
        n = (await s.execute(select(func.count()).select_from(BUser).where(BUser.bot_id == t.id, BUser.ref_by == m.from_user.id))).scalar()
    extra = f"\n🎁 Har bir faol taklif uchun +{t.cfg.get('ref_bonus', 10)} ball" if t.type == "stars" else ""
    await m.answer(f"👥 <b>Referal</b>\nTaklif qilganlar: <b>{n}</b>{extra}\n\n🔗 Havolangiz:\n{ref_link(t, m.from_user.id)}")

# ---------- balans, buyurtmalar, promo ----------
@router.message(F.text == "💰 Balans")
async def balance(m: Message, t, bu_id):
    async with SessionLocal() as s:
        bu = await s.get(BUser, bu_id)
        txs = (await s.execute(select(Tx).where(Tx.bot_id == t.id, Tx.user_id == m.from_user.id, Tx.kind == "balance").order_by(Tx.id.desc()).limit(8))).scalars().all()
    h = "\n".join(f"{x.created:%d.%m %H:%M} {'+' if x.amount > 0 else ''}{fmt(x.amount)} — {esc(x.note)}" for x in txs) or "—"
    await m.answer(f"💰 Balans: <b>{fmt(bu.balance)}</b> so'm\n\n📜 To'lov tarixi:\n{h}",
                   reply_markup=kb([[IB(text="➕ Balansni to'ldirish", callback_data="topup")]]))

@router.callback_query(F.data == "topup")
async def topup_cb(c: CallbackQuery, t, bu_id):
    async with SessionLocal() as s:
        bu = await s.get(BUser, bu_id)
        bu.state = "topup"
        await s.commit()
    contact = esc(t.cfg.get("contact", "admin"))
    await c.message.answer(f"To'lov qilgach, <b>chek rasmini</b> yuboring va rasm izohiga summani yozing (masalan: 50000).\nTo'lov rekvizitlari/aloqa: {contact}")
    await c.answer()

@router.message(F.text == "📦 Buyurtmalarim")
async def my_orders(m: Message, t):
    async with SessionLocal() as s:
        os_ = (await s.execute(select(Order).where(Order.bot_id == t.id, Order.user_id == m.from_user.id, Order.kind != "topup").order_by(Order.id.desc()).limit(10))).scalars().all()
    if not os_:
        return await m.answer("Buyurtmalar yo'q")
    await m.answer("\n".join(f"#{o.id} {esc(o.title)} — {fmt(o.amount)} — {STATUS[o.status]}" for o in os_))

@router.message(F.text == "🎟 Promo-kod")
async def promo_ask(m: Message, bu_id):
    async with SessionLocal() as s:
        bu = await s.get(BUser, bu_id)
        bu.state = "promo"
        await s.commit()
    await m.answer("🎟 Promo-kodni yuboring:")

async def apply_promo_text(m: Message, t, bu, s, code):
    p, err = await S.check_promo(s, t.id, code, m.from_user.id)
    if err:
        return err
    if p.kind == "bonus":
        s.add(PromoUse(promo_id=p.id, user_id=m.from_user.id))
        p.used += 1
        if t.type == "stars":
            bu.points += p.value
            s.add(Tx(bot_id=t.id, user_id=bu.tg_id, kind="points", amount=p.value, note=f"Promo {p.code}"))
            return f"🎁 Bonus: +{p.value} ball"
        bu.balance += p.value
        s.add(Tx(bot_id=t.id, user_id=bu.tg_id, kind="balance", amount=p.value, note=f"Promo {p.code}"))
        return f"🎁 Bonus: +{fmt(p.value)} so'm balansga qo'shildi"
    bu.promo = p.code
    return f"✅ Promo-kod qabul qilindi: {'-%d%%' % p.value if p.kind == 'percent' else '-' + fmt(p.value) + ' so`m'}. Keyingi buyurtmada qo'llanadi."

# ---------- holatli matn (promo / qidiruv / topup) ----------
@router.message(F.text & ~F.text.startswith("/"))
async def state_text(m: Message, t, bu_id, owner):
    async with SessionLocal() as s:
        bu = await s.get(BUser, bu_id)
        st = bu.state
        labels = {x for r in MENUS[t.type] for x in r}
        if st and m.text in labels:
            bu.state = ""
            await s.commit()
            raise_skip()
        if st == "promo":
            bu.state = ""
            res = await apply_promo_text(m, t, bu, s, m.text)
            await s.commit()
            return await m.answer(res)
        if st == "search":
            bu.state = ""
            await s.commit()
            q = m.text.lower()
            items = (await s.execute(select(Item).where(Item.bot_id == t.id, Item.kind == "movie", Item.active == True))).scalars().all()
            items = [i for i in items if q in i.title.lower()][:15]
            if not items:
                return await m.answer("Hech narsa topilmadi")
            return await m.answer("🔍 Natijalar:", reply_markup=kb([[IB(text=i.title, callback_data=f"mv:{i.id}")] for i in items]))
        if st == "topup":
            return await m.answer("Chek rasmini yuboring (rasm izohiga summani yozing).")
    if m.text == "🔧 Admin" and owner:
        return await admin_help(m)
    raise_skip()

@router.message(F.photo)
async def photo_state(m: Message, t, bu_id):
    async with SessionLocal() as s:
        bu = await s.get(BUser, bu_id)
        if bu.state != "topup":
            raise_skip()
        amt = int(num(m.caption, 0))
        if amt <= 0:
            return await m.answer("Rasm izohiga summani raqam bilan yozing.")
        bu.state = ""
        o = Order(bot_id=t.id, user_id=m.from_user.id, kind="topup", title=f"Balans to'ldirish {fmt(amt)}", amount=amt, extra={"file": m.photo[-1].file_id})
        s.add(o)
        await s.commit()
    await m.answer("✅ So'rov yuborildi. Admin tasdiqlagach balansingiz to'ldiriladi.")
    await notify_owner(t, o, photo=o.extra["file"])

# ---------- buyurtma yaratish va boshqarish ----------
def order_text(o: Order):
    return (f"📦 <b>Buyurtma #{o.id}</b>\n🛍 {esc(o.title)}\n💵 {fmt(o.amount)} so'm\n👤 ID: <code>{o.user_id}</code>\n"
            f"📅 {o.created:%Y-%m-%d %H:%M}\n📌 {STATUS[o.status]}")

def order_kb(o: Order):
    if o.status in ("done", "canceled"):
        return None
    if o.kind == "topup":
        return kb([[IB(text="✅ Tasdiqlash", callback_data=f"os:{o.id}:done"), IB(text="❌ Rad etish", callback_data=f"os:{o.id}:canceled")]])
    return kb([[IB(text="⏳ Jarayonda", callback_data=f"os:{o.id}:work"), IB(text="✅ Bajarildi", callback_data=f"os:{o.id}:done")],
               [IB(text="❌ Bekor qilish", callback_data=f"os:{o.id}:canceled")]])

async def notify_owner(t, o, photo=None):
    bot = tenant_bot(t)
    for uid in {t.owner_id, *t.cfg.get("admins", [])}:
        try:
            if photo:
                await bot.send_photo(uid, photo, caption=order_text(o)[:1000], reply_markup=order_kb(o))
            else:
                await bot.send_message(uid, order_text(o), reply_markup=order_kb(o))
        except Exception:
            pass

async def place_order(s, t, bu, title, amount, kind="order", item_id=None, extra=None, starts=None, ends=None):
    """Narxni, promo-kodni va balansni server tomonida tekshirib, buyurtma yaratadi."""
    disc = 0
    p = None
    if bu.promo and kind in ("order", "rent"):
        p, err = await S.check_promo(s, t.id, bu.promo, bu.tg_id)
        disc = S.discount(p, amount) if p else 0
    final = amount - disc
    if bu.balance < final:
        return None, f"❌ Balans yetarli emas. Kerak: {fmt(final)} so'm, sizda: {fmt(bu.balance)} so'm"
    bu.balance -= final
    if p and disc:
        s.add(PromoUse(promo_id=p.id, user_id=bu.tg_id))
        p.used += 1
    bu.promo = ""
    o = Order(bot_id=t.id, user_id=bu.tg_id, kind=kind, item_id=item_id, title=title, amount=final, extra=extra or {}, starts=starts, ends=ends)
    s.add(o)
    await s.flush()
    s.add(Tx(bot_id=t.id, user_id=bu.tg_id, kind="balance", amount=-final, note=f"Buyurtma #{o.id}"))
    await s.commit()
    return o, None

async def post_order_channel(t, o):
    mid = await S.channel_send(t, "orders", order_text(o))
    if mid:
        async with SessionLocal() as s:
            oo = await s.get(Order, o.id)
            oo.chan_msg = mid
            await s.commit()

@router.callback_query(F.data.startswith("os:"), IsOwner())
async def order_status(c: CallbackQuery, t):
    _, oid, st = c.data.split(":")
    async with SessionLocal() as s:
        o = await s.get(Order, int(oid))
        if not o or o.bot_id != t.id:
            return await c.answer("Topilmadi")
        if o.status in ("done", "canceled"):
            return await c.answer("Allaqachon yakunlangan")
        bu = (await s.execute(select(BUser).where(BUser.bot_id == t.id, BUser.tg_id == o.user_id))).scalar_one()
        if st == "canceled":
            if o.kind == "reward":
                bu.points += int(o.extra.get("points", 0))
                s.add(Tx(bot_id=t.id, user_id=bu.tg_id, kind="points", amount=int(o.extra.get("points", 0)), note=f"Qaytarildi #{o.id}"))
            elif o.kind in ("order", "rent"):
                bu.balance += o.amount
                s.add(Tx(bot_id=t.id, user_id=bu.tg_id, kind="balance", amount=o.amount, note=f"Qaytarildi #{o.id}"))
        if st == "done" and o.kind == "topup":
            bu.balance += o.amount
            s.add(Tx(bot_id=t.id, user_id=bu.tg_id, kind="balance", amount=o.amount, note=f"To'ldirish #{o.id}"))
        o.status = st
        await s.commit()
    try:
        await c.message.edit_reply_markup(reply_markup=order_kb(o))
    except Exception:
        pass
    await c.answer(STATUS[st])
    if o.kind != "topup" and o.chan_msg and t.order_channel and t.order_channel != t.sub_channel:
        try:
            await tenant_bot(t).edit_message_text(order_text(o), chat_id=t.order_channel, message_id=o.chan_msg)
        except Exception:
            pass
    try:
        await tenant_bot(t).send_message(o.user_id, f"📦 Buyurtma #{o.id}: {STATUS[st]}")
    except Exception:
        pass

async def receipt(t, o):
    try:
        await tenant_bot(t).send_message(o.user_id, f"🧾 <b>CHEK #{o.id}</b>\n━━━━━━━━━━\n🛍 {esc(o.title)}\n💵 {fmt(o.amount)} so'm\n📅 {o.created:%Y-%m-%d %H:%M}\n📌 {STATUS[o.status]}\n━━━━━━━━━━\nRahmat!")
    except Exception:
        pass

# ---------- katalog (donate / smm) ----------
@router.message(F.text.in_({"🛒 Katalog", "🛍 Xizmatlar"}))
async def catalog(m: Message, t):
    if t.type == "movie":
        raise_skip()
    async with SessionLocal() as s:
        cats = (await s.execute(select(Category).where(Category.bot_id == t.id).order_by(Category.id))).scalars().all()
    if not cats:
        return await m.answer("Katalog hali bo'sh")
    await m.answer("📂 Kategoriyani tanlang:", reply_markup=kb([[IB(text=c.title, callback_data=f"cat:{c.id}")] for c in cats]))

@router.callback_query(F.data.startswith("cat:"))
async def cat_open(c: CallbackQuery, t):
    async with SessionLocal() as s:
        cat = await s.get(Category, int(c.data[4:]))
        if not cat or cat.bot_id != t.id:
            return await c.answer("Topilmadi")
        items = (await s.execute(select(Item).where(Item.bot_id == t.id, Item.cat_id == cat.id, Item.active == True).order_by(Item.id))).scalars().all()
    rows = [[IB(text=f"{i.title} — {fmt(i.price)} so'm", callback_data=f"it:{i.id}")] for i in items]
    await send_photo(c.message, cat.image, f"📂 <b>{esc(cat.title)}</b>" + ("" if items else "\nHozircha mahsulot yo'q"), kb(rows) if rows else None)
    await c.answer()

@router.callback_query(F.data.startswith("it:"))
async def item_open(c: CallbackQuery, t):
    async with SessionLocal() as s:
        i = await s.get(Item, int(c.data[3:]))
    if not i or i.bot_id != t.id or not i.active:
        return await c.answer("Topilmadi")
    await send_photo(c.message, i.image, f"<b>{esc(i.title)}</b>\n💵 {fmt(i.price)} so'm\n\n{esc(i.descr)}", kb([[IB(text="🛒 Buyurtma berish", callback_data=f"buy:{i.id}:b")]]))
    await c.answer()

def item_amount(t, i, mode):
    if mode == "r":
        return int(i.extra.get("rent_price", 0))
    if i.kind in ("gift", "nft"):
        return math.ceil(i.price * float(t.cfg.get("ton_rate", 0) or 0))
    return int(i.price)

@router.callback_query(F.data.startswith("buy:"))
async def buy_confirm(c: CallbackQuery, t, bu_id):
    _, iid, mode = c.data.split(":")
    async with SessionLocal() as s:
        i = await s.get(Item, int(iid))
        bu = await s.get(BUser, bu_id)
        if not i or i.bot_id != t.id or not i.active:
            return await c.answer("Topilmadi")
        amount = item_amount(t, i, mode)
        if amount <= 0:
            return await c.answer("Narx hali belgilanmagan (admin /cfg ton_rate)", show_alert=True)
        if mode == "b" and i.kind in ("gift", "nft") and i.qty <= 0:
            return await c.answer("Tugagan", show_alert=True)
        p = None
        if bu.promo:
            p, _ = await S.check_promo(s, t.id, bu.promo, bu.tg_id)
        disc = S.discount(p, amount)
    txt = f"🛒 <b>{esc(i.title)}</b>{' (ijara ' + str(i.extra.get('rent_days', 0)) + ' kun)' if mode == 'r' else ''}\n💵 {fmt(amount)} so'm"
    if disc:
        txt += f"\n🎟 Chegirma: -{fmt(disc)} → <b>{fmt(amount - disc)}</b> so'm"
    txt += f"\n💰 Balansingiz: {fmt(bu.balance)} so'm"
    await c.message.answer(txt, reply_markup=kb([[IB(text="✅ Tasdiqlash", callback_data=f"ok:{iid}:{mode}"), IB(text="❌ Bekor", callback_data="no")]]))
    await c.answer()

@router.callback_query(F.data == "no")
async def no(c: CallbackQuery):
    await c.message.delete()
    await c.answer()

@router.callback_query(F.data.startswith("ok:"))
async def buy_ok(c: CallbackQuery, t, bu_id):
    _, iid, mode = c.data.split(":")
    async with SessionLocal() as s:
        i = await s.get(Item, int(iid))
        bu = await s.get(BUser, bu_id, with_for_update=True)
        if not i or i.bot_id != t.id or not i.active:
            return await c.answer("Topilmadi")
        amount = item_amount(t, i, mode)
        if amount <= 0:
            return await c.answer("Narx belgilanmagan", show_alert=True)
        starts = ends = None
        kind, title = "order", i.title
        if mode == "r":
            kind, title = "rent", f"🔑 Ijara: {i.title}"
            starts = datetime.utcnow()
            ends = starts + timedelta(days=int(i.extra.get("rent_days", 1)))
        elif i.kind in ("gift", "nft"):
            if i.qty <= 0:
                return await c.answer("Tugagan", show_alert=True)
            i.qty -= 1
        o, err = await place_order(s, t, bu, title, amount, kind, i.id, starts=starts, ends=ends)
        if err:
            await s.rollback()
            return await c.answer(err, show_alert=True)
    await c.message.edit_text(f"✅ Buyurtma #{o.id} qabul qilindi!")
    await receipt(t, o)
    await notify_owner(t, o)
    await post_order_channel(t, o)
    await c.answer()

# ---------- Telegram Stars do'koni (Mini App) ----------
@router.message(F.text == "⭐ Stars olish")
async def stars_shop(m: Message, t):
    if t.type != "smm" or not C.BASE:
        raise_skip()
    await m.answer("⭐ <b>Telegram Stars</b>\nUsername kiriting, miqdorni tanlang va hisobingizdan to'lang.",
                   reply_markup=kb([[IB(text="⭐ Stars olish", web_app=WebAppInfo(url=f"{C.BASE}/shop/{t.id}"))]]))

# ---------- Gift / NFT do'koni ----------
SORTS = {"l": "🆕 Latest", "o": "🕰 Oldest", "p": "💎 Price"}

async def shop_view(t, sort, bgi, page):
    async with SessionLocal() as s:
        items = (await s.execute(select(Item).where(Item.bot_id == t.id, Item.kind.in_(["gift", "nft"]), Item.active == True))).scalars().all()
    bgs = sorted({i.extra.get("bg", "") for i in items if i.extra.get("bg")})
    if bgi > 0 and bgi <= len(bgs):
        items = [i for i in items if i.extra.get("bg") == bgs[bgi - 1]]
    items.sort(key=(lambda i: -i.id) if sort == "l" else (lambda i: i.id) if sort == "o" else (lambda i: i.price))
    per = 8
    pages = max(1, math.ceil(len(items) / per))
    page = max(0, min(page, pages - 1))
    chunk = items[page * per:(page + 1) * per]
    rows, row = [], []
    for i in chunk:
        row.append(IB(text=f"{i.title} #{i.extra.get('num', i.id)} · {i.price:g} TON", callback_data=f"gi:{i.id}"))
        if len(row) == 2:
            rows.append(row); row = []
    if row:
        rows.append(row)
    rows.append([IB(text=("• " if k == sort else "") + v, callback_data=f"gs:{k}:{bgi}:0") for k, v in SORTS.items()])
    rows.append([IB(text=("• " if bgi == 0 else "") + "🎨 Hammasi", callback_data=f"gs:{sort}:0:0")] +
                [IB(text=("• " if bgi == k + 1 else "") + b[:14], callback_data=f"gs:{sort}:{k + 1}:0") for k, b in enumerate(bgs[:3])])
    if pages > 1:
        rows.append([IB(text="◀️", callback_data=f"gs:{sort}:{bgi}:{page - 1}"), IB(text=f"{page + 1}/{pages}", callback_data="noop"), IB(text="▶️", callback_data=f"gs:{sort}:{bgi}:{page + 1}")])
    return ("🎁 <b>Gift & NFT do'koni</b>" + ("" if items else "\nHozircha mahsulot yo'q")), kb(rows)

@router.message(F.text == "🎁 Gift/NFT")
async def shop(m: Message, t):
    txt, k = await shop_view(t, "l", 0, 0)
    await m.answer(txt, reply_markup=k)

@router.callback_query(F.data.startswith("gs:"))
async def shop_cb(c: CallbackQuery, t):
    _, sort, bgi, page = c.data.split(":")
    txt, k = await shop_view(t, sort, int(bgi), int(page))
    try:
        await c.message.edit_text(txt, reply_markup=k)
    except Exception:
        pass
    await c.answer()

@router.callback_query(F.data == "noop")
async def noop(c: CallbackQuery):
    await c.answer()

@router.callback_query(F.data.startswith("gi:"))
async def gift_open(c: CallbackQuery, t):
    async with SessionLocal() as s:
        i = await s.get(Item, int(c.data[3:]))
    if not i or i.bot_id != t.id:
        return await c.answer("Topilmadi")
    e = i.extra
    txt = (f"<b>{esc(i.title)}</b>\n🆔 ID: {esc(e.get('num', i.id))}\n📦 Soni: {i.qty}\n💎 Narx: <b>{i.price:g} TON</b>\n🎨 Fon: {esc(e.get('bg', '—'))}\n\n{esc(i.descr)}")
    rows = [[IB(text="💳 Sotib olish", callback_data=f"buy:{i.id}:b")]]
    if e.get("rent_price"):
        rows.append([IB(text=f"🔑 Ijara: {fmt(e['rent_price'])} so'm / {e.get('rent_days', 1)} kun", callback_data=f"buy:{i.id}:r")])
    await send_photo(c.message, i.image, txt, kb(rows))
    await c.answer()

@router.message(F.text == "🔑 Ijaralarim")
async def rentals(m: Message, t):
    async with SessionLocal() as s:
        rs = (await s.execute(select(Order).where(Order.bot_id == t.id, Order.user_id == m.from_user.id, Order.kind == "rent", Order.status != "canceled").order_by(Order.id.desc()).limit(20))).scalars().all()
    now_ = datetime.utcnow()
    act = [r for r in rs if r.ends and r.ends > now_]
    old = [r for r in rs if not (r.ends and r.ends > now_)]
    f = lambda r: f"#{r.id} {esc(r.title)}\n   {r.starts:%d.%m.%Y} → {r.ends:%d.%m.%Y} · {fmt(r.amount)} so'm"
    await m.answer("🟢 <b>Faol ijaralar</b>\n" + ("\n".join(map(f, act)) or "—") + "\n\n🔴 <b>Muddati tugagan</b>\n" + ("\n".join(map(f, old)) or "—"))

# ---------- Konkurs ----------
async def active_contest(s, t):
    return (await s.execute(select(Contest).where(Contest.bot_id == t.id, Contest.status == "active").order_by(Contest.id.desc()))).scalars().first()

@router.message(F.text == "🎁 Konkurs")
async def contest_show(m: Message, t):
    async with SessionLocal() as s:
        c = await active_contest(s, t)
        if not c:
            return await m.answer("Hozircha faol konkurs yo'q")
        n = (await s.execute(select(func.count()).select_from(Entry).where(Entry.contest_id == c.id))).scalar()
        joined = (await s.execute(select(Entry).where(Entry.contest_id == c.id, Entry.user_id == m.from_user.id))).scalar_one_or_none()
    txt = f"🎁 <b>{esc(c.title)}</b>\n🏆 Sovg'a: {esc(c.prize)}\n👑 G'oliblar: {c.winners}\n⏰ Tugash: {c.ends:%d.%m.%Y %H:%M} (UTC)\n👥 Qatnashchilar: {n}"
    await m.answer(txt, reply_markup=None if joined else kb([[IB(text="✅ Qatnashish", callback_data=f"cj:{c.id}")]]))
    if joined:
        await m.answer("✅ Siz qatnashyapsiz. Do'stlaringizni taklif qiling — imkoniyat oshadi (👥 Referal).")

@router.callback_query(F.data.startswith("cj:"))
async def contest_join(c: CallbackQuery, t):
    async with SessionLocal() as s:
        ct = await s.get(Contest, int(c.data[3:]))
        if not ct or ct.bot_id != t.id or ct.status != "active" or ct.ends < datetime.utcnow():
            return await c.answer("Konkurs tugagan", show_alert=True)
        ex = (await s.execute(select(Entry).where(Entry.contest_id == ct.id, Entry.user_id == c.from_user.id))).scalar_one_or_none()
        if not ex:
            s.add(Entry(contest_id=ct.id, bot_id=t.id, user_id=c.from_user.id))
            await s.commit()
    await c.answer("✅ Qatnashyapsiz!", show_alert=True)

@router.message(F.text == "📊 Qatnashchilar")
async def contest_stats(m: Message, t):
    async with SessionLocal() as s:
        c = await active_contest(s, t)
        if not c:
            return await m.answer("Faol konkurs yo'q")
        ents = (await s.execute(select(Entry.user_id).where(Entry.contest_id == c.id))).scalars().all()
        refs = (await s.execute(select(func.count()).select_from(BUser).where(BUser.bot_id == t.id, BUser.ref_by == m.from_user.id, BUser.tg_id.in_(ents or [0])))).scalar()
    await m.answer(f"📊 Qatnashchilar: <b>{len(ents)}</b>\n{'✅ Siz qatnashyapsiz' if m.from_user.id in ents else '❌ Siz qatnashmayapsiz'}\n👥 Sizning referallaringiz (konkursda): {refs}\n🎲 Sizning imkoniyat vazni: {1 + refs}")

async def finish_contest(t, cid):
    async with SessionLocal() as s:
        c = await s.get(Contest, cid)
        if not c or c.status != "active":
            return None
        ents = (await s.execute(select(Entry.user_id).where(Entry.contest_id == c.id))).scalars().all()
        weights = {}
        if ents:
            rows = (await s.execute(select(BUser.ref_by).where(BUser.bot_id == t.id, BUser.ref_by.in_(ents), BUser.tg_id.in_(ents)))).scalars().all()
            for r in rows:
                weights[r] = weights.get(r, 0) + 1
        pool = list(ents)
        winners = []
        for _ in range(min(c.winners, len(pool))):
            w = random.choices(pool, weights=[1 + weights.get(u, 0) for u in pool])[0]
            winners.append(w)
            pool.remove(w)
        c.status, c.result = "ended", winners
        await s.commit()
    bot = tenant_bot(t)
    txt = f"🏁 <b>{esc(c.title)}</b> yakunlandi!\n🏆 Sovg'a: {esc(c.prize)}\n👑 G'oliblar: " + (", ".join(f"<code>{w}</code>" for w in winners) or "—")
    for uid in set(ents) | {t.owner_id}:
        try:
            await bot.send_message(uid, txt + ("\n\n🎉 Tabriklaymiz!" if uid in winners else ""))
        except Exception:
            pass
        await asyncio.sleep(0.05)
    return winners

# ---------- Stars: vazifalar, kunlik, reyting ----------
@router.message(F.text == "✅ Vazifalar")
async def tasks(m: Message, t):
    day = date.today().isoformat()
    async with SessionLocal() as s:
        ts = (await s.execute(select(Item).where(Item.bot_id == t.id, Item.kind == "task", Item.active == True).order_by(Item.id))).scalars().all()
        done = set((await s.execute(select(TaskDone.item_id, TaskDone.day).where(TaskDone.bot_id == t.id, TaskDone.user_id == m.from_user.id))).all())
    rows = []
    for x in ts:
        d = (x.id, day if x.extra.get("daily") else "once") in done
        rows.append([IB(text=f"{'✔️' if d else '▫️'} {x.title} +{int(x.price)}", callback_data=f"tk:{x.id}")])
    await m.answer("✅ <b>Vazifalar</b>" if rows else "Hozircha vazifa yo'q", reply_markup=kb(rows) if rows else None)

@router.callback_query(F.data.startswith("tk:"))
async def task_open(c: CallbackQuery, t):
    async with SessionLocal() as s:
        x = await s.get(Item, int(c.data[3:]))
    if not x or x.bot_id != t.id:
        return await c.answer("Topilmadi")
    rows = ([[IB(text="🔗 Ochish", url=x.extra["url"])]] if str(x.extra.get("url", "")).startswith("http") else [])
    rows.append([IB(text="✅ Bajardim", callback_data=f"td:{x.id}")])
    await c.message.answer(f"<b>{esc(x.title)}</b>\n🎯 +{int(x.price)} ball {'(kunlik)' if x.extra.get('daily') else ''}\n\n{esc(x.descr)}", reply_markup=kb(rows))
    await c.answer()

@router.callback_query(F.data.startswith("td:"))
async def task_done(c: CallbackQuery, t, bu_id):
    day = date.today().isoformat()
    async with SessionLocal() as s:
        x = await s.get(Item, int(c.data[3:]))
        bu = await s.get(BUser, bu_id)
        if not x or x.bot_id != t.id or x.kind != "task":
            return await c.answer("Topilmadi")
        chat = x.extra.get("chat")
        if chat:
            ok, _ = await check_sub(tenant_bot(t), chat, c.from_user.id)
            if not ok:
                return await c.answer("❌ Vazifa bajarilmagan (kanalga obuna bo'ling)", show_alert=True)
        key = day if x.extra.get("daily") else "once"
        n_today = (await s.execute(select(func.count()).select_from(TaskDone).where(TaskDone.bot_id == t.id, TaskDone.user_id == bu.tg_id, TaskDone.day == day))).scalar()
        if n_today >= 30:
            return await c.answer("Kunlik limitga yetdingiz", show_alert=True)
        s.add(TaskDone(bot_id=t.id, user_id=bu.tg_id, item_id=x.id, day=key))
        try:
            await s.flush()
        except Exception:
            await s.rollback()
            return await c.answer("Siz buni bajargansiz", show_alert=True)
        pts = int(x.price)
        bu.points += pts
        s.add(Tx(bot_id=t.id, user_id=bu.tg_id, kind="points", amount=pts, note=f"Vazifa: {x.title}"[:190]))
        ref_msg = None
        if bu.ref_by and not bu.ref_paid and bu.ref_by != bu.tg_id:  # referal faqat 1-vazifadan keyin hisoblanadi (soxta akkauntlardan himoya)
            r = (await s.execute(select(BUser).where(BUser.bot_id == t.id, BUser.tg_id == bu.ref_by))).scalar_one_or_none()
            if r:
                b = int(t.cfg.get("ref_bonus", 10))
                r.points += b
                s.add(Tx(bot_id=t.id, user_id=r.tg_id, kind="points", amount=b, note="Referal bonusi"))
                bu.ref_paid = True
                ref_msg = (r.tg_id, b)
        await s.commit()
    if ref_msg:
        try:
            await tenant_bot(t).send_message(ref_msg[0], f"👥 Referalingiz faol bo'ldi: +{ref_msg[1]} ball")
        except Exception:
            pass
    await c.answer(f"✅ +{pts} ball", show_alert=True)

@router.message(F.text == "📅 Kunlik bonus")
async def daily(m: Message, t, bu_id):
    today = date.today().isoformat()
    async with SessionLocal() as s:
        bu = await s.get(BUser, bu_id)
        if bu.last_daily == today:
            return await m.answer("⏳ Bugungi bonusni olgansiz. Ertaga qaytib keling.")
        b = int(t.cfg.get("daily", 5))
        bu.last_daily = today
        bu.points += b
        s.add(Tx(bot_id=t.id, user_id=bu.tg_id, kind="points", amount=b, note="Kunlik bonus"))
        await s.commit()
    await m.answer(f"🎁 Kunlik bonus: +{b} ball\n⭐ Jami: {bu.points}")

@router.message(F.text == "🏆 Reyting")
async def rating(m: Message, t):
    async with SessionLocal() as s:
        top = (await s.execute(select(BUser).where(BUser.bot_id == t.id).order_by(BUser.points.desc()).limit(10))).scalars().all()
    await m.answer("🏆 <b>Reyting</b>\n" + "\n".join(f"{k + 1}. {esc(u.name)[:25]} — {u.points}" for k, u in enumerate(top)))

@router.message(F.text == "📜 Tarix")
async def history(m: Message, t):
    async with SessionLocal() as s:
        bu = (await s.execute(select(BUser).where(BUser.bot_id == t.id, BUser.tg_id == m.from_user.id))).scalar_one()
        txs = (await s.execute(select(Tx).where(Tx.bot_id == t.id, Tx.user_id == m.from_user.id, Tx.kind == "points").order_by(Tx.id.desc()).limit(15))).scalars().all()
    await m.answer(f"⭐ Ballaringiz: <b>{bu.points}</b>\n\n" + ("\n".join(f"{x.created:%d.%m %H:%M} {'+' if x.amount > 0 else ''}{x.amount} — {esc(x.note)}" for x in txs) or "Tarix bo'sh"))

@router.message(F.text == "⭐ Almashtirish")
async def convert(m: Message, t, bu_id):
    rate = max(1, int(t.cfg.get("rate", 100)))
    async with SessionLocal() as s:
        bu = await s.get(BUser, bu_id)
    opts = [n for n in (1, 5, 10, 25, 50, 100) if n * rate <= bu.points]
    await m.answer(f"⭐ Almashtirish: <b>{rate} ball = 1 Telegram Star</b>\nBallaringiz: {bu.points}",
                   reply_markup=kb([r for r in ([IB(text=f"{n} ⭐ ({n * rate} ball)", callback_data=f"cv:{n}") for n in opts[:3]], [IB(text=f"{n} ⭐ ({n * rate} ball)", callback_data=f"cv:{n}") for n in opts[3:6]]) if r]) if opts else None)
    if not opts:
        await m.answer(f"Almashtirish uchun kamida {rate} ball kerak.")

@router.callback_query(F.data.startswith("cv:"))
async def convert_do(c: CallbackQuery, t, bu_id):
    n = int(c.data[3:])
    rate = max(1, int(t.cfg.get("rate", 100)))
    async with SessionLocal() as s:
        bu = await s.get(BUser, bu_id, with_for_update=True)
        if n <= 0 or bu.points < n * rate:
            return await c.answer("Ball yetarli emas", show_alert=True)
        bu.points -= n * rate
        o = Order(bot_id=t.id, user_id=bu.tg_id, kind="reward", title=f"⭐ {n} Telegram Stars", amount=0, extra={"points": n * rate, "stars": n})
        s.add(o)
        await s.flush()
        s.add(Tx(bot_id=t.id, user_id=bu.tg_id, kind="points", amount=-n * rate, note=f"Mukofot so'rovi #{o.id}"))
        await s.commit()
    await c.message.edit_text(f"✅ Mukofot so'rovi #{o.id} yuborildi: {n} ⭐")
    await notify_owner(t, o)
    await post_order_channel(t, o)
    await c.answer()

# ---------- Kino ----------
async def movie_list(m, t, items, title):
    if not items:
        return await m.answer("Hech narsa yo'q")
    await m.answer(title, reply_markup=kb([[IB(text=f"{i.title} ({i.extra.get('year', '')})".replace(" ()", ""), callback_data=f"mv:{i.id}")] for i in items]))

@router.message(F.text == "🎬 Katalog")
async def movies(m: Message, t):
    async with SessionLocal() as s:
        items = (await s.execute(select(Item).where(Item.bot_id == t.id, Item.kind == "movie", Item.active == True).order_by(Item.title).limit(30))).scalars().all()
    await movie_list(m, t, items, "🎬 Kino katalogi:")

@router.message(F.text == "🆕 Yangi kinolar")
async def movies_new(m: Message, t):
    async with SessionLocal() as s:
        items = (await s.execute(select(Item).where(Item.bot_id == t.id, Item.kind == "movie", Item.active == True).order_by(Item.id.desc()).limit(10))).scalars().all()
    await movie_list(m, t, items, "🆕 Yangi kinolar:")

@router.message(F.text == "🔍 Qidirish")
async def movie_search(m: Message, bu_id):
    async with SessionLocal() as s:
        bu = await s.get(BUser, bu_id)
        bu.state = "search"
        await s.commit()
    await m.answer("🔍 Kino nomini yozing:")

@router.message(F.text == "🎭 Janrlar")
async def genres(m: Message, t):
    async with SessionLocal() as s:
        items = (await s.execute(select(Item).where(Item.bot_id == t.id, Item.kind == "movie", Item.active == True))).scalars().all()
    gs = sorted({i.extra.get("genre", "").strip().title() for i in items if i.extra.get("genre")})
    if not gs:
        return await m.answer("Janrlar yo'q")
    await m.answer("🎭 Janrni tanlang:", reply_markup=kb([[IB(text=g, callback_data=f"gn:{g[:40]}")] for g in gs[:30]]))

@router.callback_query(F.data.startswith("gn:"))
async def genre_open(c: CallbackQuery, t):
    g = c.data[3:].lower()
    async with SessionLocal() as s:
        items = (await s.execute(select(Item).where(Item.bot_id == t.id, Item.kind == "movie", Item.active == True))).scalars().all()
    items = [i for i in items if i.extra.get("genre", "").strip().lower().startswith(g)][:30]
    await movie_list(c.message, t, items, f"🎭 {esc(g.title())}:")
    await c.answer()

@router.callback_query(F.data.startswith("mv:"))
async def movie_open(c: CallbackQuery, t):
    async with SessionLocal() as s:
        i = await s.get(Item, int(c.data[3:]))
        if not i or i.bot_id != t.id:
            return await c.answer("Topilmadi")
        i.qty += 1  # ko'rishlar soni
        fav = (await s.execute(select(Fav).where(Fav.bot_id == t.id, Fav.user_id == c.from_user.id, Fav.item_id == i.id))).scalar_one_or_none()
        await s.commit()
    e = i.extra
    rows = []
    if str(e.get("url", "")).startswith("http"):
        rows.append([IB(text="▶️ Tomosha qilish", url=e["url"])])
    rows.append([IB(text="💔 Sevimlilardan olib tashlash" if fav else "❤️ Sevimlilarga", callback_data=f"fv:{i.id}")])
    await send_photo(c.message, i.image, f"🎬 <b>{esc(i.title)}</b>\n🎭 {esc(e.get('genre', ''))}  📅 {esc(e.get('year', ''))}\n\n{esc(i.descr)}", kb(rows))
    await c.answer()

@router.callback_query(F.data.startswith("fv:"))
async def fav_toggle(c: CallbackQuery, t):
    iid = int(c.data[3:])
    async with SessionLocal() as s:
        f = (await s.execute(select(Fav).where(Fav.bot_id == t.id, Fav.user_id == c.from_user.id, Fav.item_id == iid))).scalar_one_or_none()
        if f:
            await s.delete(f)
        else:
            s.add(Fav(bot_id=t.id, user_id=c.from_user.id, item_id=iid))
        await s.commit()
    await c.answer("💔 Olib tashlandi" if f else "❤️ Qo'shildi")

@router.message(F.text == "❤️ Sevimlilar")
async def favs(m: Message, t):
    async with SessionLocal() as s:
        ids = (await s.execute(select(Fav.item_id).where(Fav.bot_id == t.id, Fav.user_id == m.from_user.id))).scalars().all()
        items = (await s.execute(select(Item).where(Item.bot_id == t.id, Item.id.in_(ids or [0])))).scalars().all()
    await movie_list(m, t, items, "❤️ Sevimlilar:")

# ---------- Bot egasi (admin) buyruqlari ----------
HELP = """🔧 <b>Admin buyruqlari</b>
/stats — statistika
/setwelcome matn — boshlang'ich matn
/setimage — rasm yuborib izohga /setimage yozing
/setname nom — bot nomi
/addbtn Tugma | matn · /delbtn Tugma — menyu tugmalari
/cfg kalit qiymat — rate, daily, ref_bonus, ton_rate, contact, star_price (1 Stars narxi, so'm), card (to'lov kartasi)
<b>Kanallar (alohida 3 ta):</b>
/setsub @kanal [havola] — majburiy obuna
/setpromo @kanal — promo e'lonlari
/setorders @kanal — buyurtmalar
/clearch sub|promo|orders
<b>Promo:</b> /addpromo KOD|percent/fixed/bonus|qiymat|limit|userlimit|kun
/promos · /delpromo KOD
<b>Buyurtmalar:</b> /orders · /addbal ID summa · /broadcast matn
<b>Katalog (donate/smm):</b> /addcat nom (rasm bilan) · /catimg ID (rasm) · /editcat ID|nom · /delcat ID · /cats
/additem kat_ID|nom|narx|tavsif (rasm bilan) · /edititem ID|maydon|qiymat · /delitem ID · /items
<b>Gift/NFT:</b> /addgift nom|raqam|TON narx|soni|fon|ijara narxi|ijara kun (rasm bilan) · /addnft (xuddi shunday)
<b>Kino:</b> /addmovie nom|janr|yil|havola|tavsif (poster bilan)
<b>Stars:</b> /addtask nom|ball|kunlik(0/1)|havola|kanal
<b>Konkurs:</b> /newcontest nom|sovg'a|g'oliblar soni|soat · /endcontest
Maydonlar: title, price, descr, qty, active, rent_price, rent_days, bg, genre, url"""

@router.message(Command("admin"), IsOwner())
async def admin_help(m: Message):
    await m.answer(HELP)

@router.message(Command("stats"), IsOwner())
async def stats(m: Message, t):
    async with SessionLocal() as s:
        q = lambda M, *w: s.execute(select(func.count()).select_from(M).where(M.bot_id == t.id, *w))
        users = (await q(BUser)).scalar()
        orders = (await q(Order, Order.kind != "topup")).scalar()
        done = (await q(Order, Order.status == "done", Order.kind != "topup")).scalar()
        rev = (await s.execute(select(func.coalesce(func.sum(Order.amount), 0)).where(Order.bot_id == t.id, Order.status == "done", Order.kind.in_(["order", "rent"])))).scalar()
        items = (await q(Item)).scalar()
        views = (await s.execute(select(func.coalesce(func.sum(Item.qty), 0)).where(Item.bot_id == t.id, Item.kind == "movie"))).scalar()
    await m.answer(f"📊 Foydalanuvchilar: {users}\n📦 Buyurtmalar: {orders} (bajarilgan {done})\n💵 Tushum: {fmt(rev)} so'm\n🗂 Elementlar: {items}\n🎬 Kino ko'rishlar: {views}\n⏳ Obuna: {S.days_left(t)} kun qoldi")

async def upd_cfg(t, **kw):
    async with SessionLocal() as s:
        row = await s.get(TBot, t.id)
        row.cfg = {**row.cfg, **kw}
        await s.commit()

@router.message(Command("setwelcome"), IsOwner())
async def c_welcome(m: Message, t):
    await upd_cfg(t, welcome=args(m)[:1000]); await m.answer("✅ Saqlandi")

@router.message(Command("setimage"), IsOwner())
async def c_image(m: Message, t):
    p = photo_id(m)
    if not p:
        return await m.answer("Rasm yuboring va izohga /setimage yozing")
    await upd_cfg(t, image=p); await m.answer("✅ Rasm saqlandi")

@router.message(Command("setname"), IsOwner())
async def c_name(m: Message, t):
    n = args(m)[:60]
    if not n:
        return await m.answer("/setname Nom")
    async with SessionLocal() as s:
        row = await s.get(TBot, t.id)
        row.name = n
        row.cfg = {**row.cfg, "title": n}
        await s.commit()
    try:
        await tenant_bot(t).set_my_name(n)
    except Exception:
        pass
    await m.answer("✅ Nom o'zgartirildi")

@router.message(Command("addbtn"), IsOwner())
async def c_addbtn(m: Message, t):
    a, b = parts(m, 2)[:2]
    if not a or not b:
        return await m.answer("/addbtn Tugma | matn")
    btns = dict(t.cfg.get("buttons", {})); btns[a[:30]] = b[:1000]
    await upd_cfg(t, buttons=btns); await m.answer("✅ Tugma qo'shildi (/start bosing)")

@router.message(Command("delbtn"), IsOwner())
async def c_delbtn(m: Message, t):
    btns = dict(t.cfg.get("buttons", {})); btns.pop(args(m), None)
    await upd_cfg(t, buttons=btns); await m.answer("✅ O'chirildi")

@router.message(Command("cfg"), IsOwner())
async def c_cfg(m: Message, t):
    p = args(m).split(maxsplit=1)
    keys = ("rate", "daily", "ref_bonus", "ton_rate", "contact", "star_price", "card")
    if len(p) < 2 or p[0] not in keys:
        return await m.answer("/cfg kalit qiymat\nKalitlar: " + ", ".join(keys) + "\nMasalan: /cfg star_price 220\nHozir: " + ", ".join(f"{k}={esc(t.cfg.get(k))}" for k in keys))
    v = p[1] if p[0] in ("contact", "card") else num(p[1])
    await upd_cfg(t, **{p[0]: v}); await m.answer("✅ Saqlandi")

async def chan_cmd(m: Message, t, which):
    a = args(m).split()
    if not a:
        return await m.answer(f"/set{which if which != 'orders' else 'orders'} @kanal  — bot kanalda admin bo'lishi shart")
    async with SessionLocal() as s:
        row = await s.get(TBot, t.id)
        try:
            title = await S.set_channel(s, row, which, a[0], a[1] if len(a) > 1 else "")
        except ValueError as e:
            return await m.answer(f"❌ {esc(e)}")
    await m.answer(f"✅ Kanal ulandi: {esc(title)}")

@router.message(Command("setsub"), IsOwner())
async def c_setsub(m: Message, t): await chan_cmd(m, t, "sub")
@router.message(Command("setpromo"), IsOwner())
async def c_setpromo(m: Message, t): await chan_cmd(m, t, "promo")
@router.message(Command("setorders"), IsOwner())
async def c_setorders(m: Message, t): await chan_cmd(m, t, "orders")

@router.message(Command("clearch"), IsOwner())
async def c_clearch(m: Message, t):
    w = args(m)
    if w not in S.CH:
        return await m.answer("/clearch sub|promo|orders")
    async with SessionLocal() as s:
        await S.set_channel(s, await s.get(TBot, t.id), w, "")
    await m.answer("✅ O'chirildi")

@router.message(Command("addpromo"), IsOwner())
async def c_addpromo(m: Message, t):
    c, k, v, mx, pu, d = parts(m, 6)
    if not c or k not in ("percent", "fixed", "bonus") or num(v) <= 0:
        return await m.answer("/addpromo KOD|percent/fixed/bonus|qiymat|umumiy limit|userga limit|kun")
    if k == "percent" and num(v) > 100:
        return await m.answer("Foiz 100 dan oshmasin")
    async with SessionLocal() as s:
        if (await s.execute(select(Promo).where(Promo.bot_id == t.id, Promo.code == c.upper()))).scalars().first():
            return await m.answer("Bunday kod bor")
        p = Promo(bot_id=t.id, code=c.upper(), kind=k, value=int(num(v)), max_uses=int(num(mx)), per_user=int(num(pu, 1)) or 1,
                  expires=datetime.utcnow() + timedelta(days=num(d)) if num(d) > 0 else None)
        s.add(p)
        await s.commit()
    await m.answer("✅ Promo yaratildi")
    desc = {"percent": f"-{p.value}%", "fixed": f"-{fmt(p.value)} so'm", "bonus": f"+{fmt(p.value)} bonus"}[k]
    await S.channel_send(t, "promo", f"🎟 <b>Yangi promo-kod!</b>\nKod: <code>{esc(p.code)}</code>\nImtiyoz: {desc}" + (f"\n⏰ {p.expires:%d.%m.%Y} gacha" if p.expires else ""))

@router.message(Command("promos"), IsOwner())
async def c_promos(m: Message, t):
    async with SessionLocal() as s:
        ps = (await s.execute(select(Promo).where(Promo.bot_id == t.id).order_by(Promo.id.desc()).limit(30))).scalars().all()
    await m.answer("\n".join(f"<code>{esc(p.code)}</code> {p.kind} {p.value} · ishlatilgan {p.used}/{p.max_uses or '∞'}" for p in ps) or "Promo yo'q")

@router.message(Command("delpromo"), IsOwner())
async def c_delpromo(m: Message, t):
    async with SessionLocal() as s:
        p = (await s.execute(select(Promo).where(Promo.bot_id == t.id, Promo.code == args(m).upper()))).scalars().first()
        if p:
            p.active = False
            await s.commit()
    await m.answer("✅ O'chirildi" if p else "Topilmadi")

@router.message(Command("orders"), IsOwner())
async def c_orders(m: Message, t):
    async with SessionLocal() as s:
        os_ = (await s.execute(select(Order).where(Order.bot_id == t.id, Order.status.in_(["new", "work"])).order_by(Order.id.desc()).limit(10))).scalars().all()
    if not os_:
        return await m.answer("Yangi buyurtma yo'q")
    for o in os_:
        await m.answer(order_text(o), reply_markup=order_kb(o))

@router.message(Command("addbal"), IsOwner())
async def c_addbal(m: Message, t):
    a = args(m).split()
    if len(a) != 2 or not a[0].isdigit():
        return await m.answer("/addbal user_ID summa")
    async with SessionLocal() as s:
        bu = (await s.execute(select(BUser).where(BUser.bot_id == t.id, BUser.tg_id == int(a[0])))).scalar_one_or_none()
        if not bu:
            return await m.answer("Foydalanuvchi topilmadi")
        amt = int(num(a[1]))
        bu.balance += amt
        s.add(Tx(bot_id=t.id, user_id=bu.tg_id, kind="balance", amount=amt, note="Admin tomonidan"))
        await s.commit()
    await m.answer(f"✅ Balans: {fmt(bu.balance)}")

@router.message(Command("broadcast"), IsOwner())
async def c_broadcast(m: Message, t):
    txt = args(m)
    if not txt:
        return await m.answer("/broadcast matn")
    async with SessionLocal() as s:
        ids = (await s.execute(select(BUser.tg_id).where(BUser.bot_id == t.id, BUser.banned == False))).scalars().all()
    await m.answer(f"📣 {len(ids)} ta foydalanuvchiga yuborilmoqda...")
    async def run():
        ok = 0
        for u in ids:
            try:
                await tenant_bot(t).send_message(u, esc(txt)); ok += 1
            except Exception:
                pass
            await asyncio.sleep(0.05)
        await tenant_bot(t).send_message(t.owner_id, f"✅ Yuborildi: {ok}/{len(ids)}")
    asyncio.create_task(run())

# --- katalog boshqaruvi ---
@router.message(Command("addcat"), IsOwner())
async def c_addcat(m: Message, t):
    n = args(m)
    if not n:
        return await m.answer("/addcat Nom (rasm bilan yuborsangiz kategoriya rasmi bo'ladi)")
    async with SessionLocal() as s:
        c = Category(bot_id=t.id, title=n[:120], image=photo_id(m))
        s.add(c); await s.commit()
    await m.answer(f"✅ Kategoriya #{c.id}")

async def own(s, M, t, id_):
    x = await s.get(M, int(id_)) if str(id_).isdigit() else None
    return x if x and x.bot_id == t.id else None

@router.message(Command("catimg"), IsOwner())
async def c_catimg(m: Message, t):
    async with SessionLocal() as s:
        c = await own(s, Category, t, args(m))
        p = photo_id(m)
        if not c or not p:
            return await m.answer("Rasm yuborib izohga /catimg ID yozing")
        c.image = p; await s.commit()
    await m.answer("✅ Rasm o'rnatildi")

@router.message(Command("editcat"), IsOwner())
async def c_editcat(m: Message, t):
    i, n = parts(m, 2)[:2]
    async with SessionLocal() as s:
        c = await own(s, Category, t, i)
        if not c or not n:
            return await m.answer("/editcat ID|Yangi nom")
        c.title = n[:120]; await s.commit()
    await m.answer("✅")

@router.message(Command("delcat"), IsOwner())
async def c_delcat(m: Message, t):
    async with SessionLocal() as s:
        c = await own(s, Category, t, args(m))
        if not c:
            return await m.answer("Topilmadi")
        for it in (await s.execute(select(Item).where(Item.bot_id == t.id, Item.cat_id == c.id))).scalars().all():
            await s.delete(it)
        await s.delete(c); await s.commit()
    await m.answer("✅ O'chirildi")

@router.message(Command("cats"), IsOwner())
async def c_cats(m: Message, t):
    async with SessionLocal() as s:
        cs = (await s.execute(select(Category).where(Category.bot_id == t.id))).scalars().all()
    await m.answer("\n".join(f"#{c.id} {esc(c.title)} {'🖼' if c.image else ''}" for c in cs) or "Yo'q")

@router.message(Command("items"), IsOwner())
async def c_items(m: Message, t):
    async with SessionLocal() as s:
        its = (await s.execute(select(Item).where(Item.bot_id == t.id).order_by(Item.id.desc()).limit(40))).scalars().all()
    await m.answer("\n".join(f"#{i.id} [{i.kind}] {esc(i.title)} — {i.price:g} {'✔' if i.active else '✖'}" for i in its) or "Yo'q")

@router.message(Command("additem"), IsOwner())
async def c_additem(m: Message, t):
    c, n, p, d = parts(m, 4)[:4]
    async with SessionLocal() as s:
        cat = await own(s, Category, t, c)
        if not cat or not n or num(p, -1) < 0:
            return await m.answer("/additem kategoriya_ID|nom|narx|tavsif (rasm bilan)")
        i = Item(bot_id=t.id, kind="product", cat_id=cat.id, title=n[:200], price=num(p), descr=d, image=photo_id(m))
        s.add(i); await s.commit()
    await m.answer(f"✅ Mahsulot #{i.id}")

async def add_gift(m: Message, t, kind):
    n, num_, ton, q, bg, rp, rd = parts(m, 7)[:7]
    if not n or num(ton, -1) < 0:
        return await m.answer(f"/add{kind} nom|raqam|TON narx|soni|fon|ijara narxi(so'm)|ijara kun (rasm bilan)")
    async with SessionLocal() as s:
        i = Item(bot_id=t.id, kind=kind, title=n[:200], price=num(ton), qty=int(num(q, 1)), image=photo_id(m),
                 extra={"num": num_ or "", "bg": bg, "rent_price": int(num(rp)), "rent_days": int(num(rd, 1)) or 1})
        s.add(i); await s.commit()
    await m.answer(f"✅ #{i.id}")

@router.message(Command("addgift"), IsOwner())
async def c_addgift(m: Message, t): await add_gift(m, t, "gift")
@router.message(Command("addnft"), IsOwner())
async def c_addnft(m: Message, t): await add_gift(m, t, "nft")

@router.message(Command("addmovie"), IsOwner())
async def c_addmovie(m: Message, t):
    n, g, y, u, d = parts(m, 5)[:5]
    if not n:
        return await m.answer("/addmovie nom|janr|yil|havola|tavsif (poster bilan). Faqat tarqatishga ruxsat etilgan havolalar!")
    async with SessionLocal() as s:
        i = Item(bot_id=t.id, kind="movie", title=n[:200], descr=d, image=photo_id(m), extra={"genre": g, "year": y, "url": u})
        s.add(i); await s.commit()
    await m.answer(f"✅ Kino #{i.id}")

@router.message(Command("addtask"), IsOwner())
async def c_addtask(m: Message, t):
    n, p, dl, u, ch = parts(m, 5)[:5]
    if not n or num(p) <= 0:
        return await m.answer("/addtask nom|ball|kunlik(0/1)|havola|kanal(@username, tekshiruv uchun)")
    async with SessionLocal() as s:
        i = Item(bot_id=t.id, kind="task", title=n[:200], price=int(num(p)), extra={"daily": dl == "1", "url": u, "chat": ch})
        s.add(i); await s.commit()
    await m.answer(f"✅ Vazifa #{i.id}")

@router.message(Command("edititem"), IsOwner())
async def c_edititem(m: Message, t):
    i, f, v = parts(m, 3)[:3]
    async with SessionLocal() as s:
        it = await own(s, Item, t, i)
        if not it:
            return await m.answer("/edititem ID|maydon|qiymat")
        if f in ("title", "descr"):
            setattr(it, f, v)
        elif f in ("price", "qty"):
            setattr(it, f, num(v) if f == "price" else int(num(v)))
        elif f == "active":
            it.active = v in ("1", "true", "ha")
        elif f in ("rent_price", "rent_days", "bg", "genre", "url", "year", "num"):
            it.extra = {**it.extra, f: int(num(v)) if f.startswith("rent") else v}
        elif f == "image" and photo_id(m):
            it.image = photo_id(m)
        else:
            return await m.answer("Noto'g'ri maydon")
        await s.commit()
    await m.answer("✅ Yangilandi")

@router.message(Command("delitem"), IsOwner())
async def c_delitem(m: Message, t):
    async with SessionLocal() as s:
        it = await own(s, Item, t, args(m))
        if not it:
            return await m.answer("Topilmadi")
        await s.delete(it); await s.commit()
    await m.answer("✅ O'chirildi")

@router.message(Command("newcontest"), IsOwner())
async def c_newcontest(m: Message, t):
    n, p, w, h = parts(m, 4)[:4]
    if not n or num(h) <= 0:
        return await m.answer("/newcontest nom|sovg'a|g'oliblar soni|davomiyligi (soat)")
    async with SessionLocal() as s:
        if await active_contest(s, t):
            return await m.answer("Avval faol konkursni tugating: /endcontest")
        c = Contest(bot_id=t.id, title=n[:200], prize=p[:300], winners=max(1, int(num(w, 1))), ends=datetime.utcnow() + timedelta(hours=num(h)))
        s.add(c); await s.commit()
    await m.answer(f"✅ Konkurs boshlandi. Tugash: {c.ends:%d.%m.%Y %H:%M} UTC")

@router.message(Command("endcontest"), IsOwner())
async def c_endcontest(m: Message, t):
    async with SessionLocal() as s:
        c = await active_contest(s, t)
    if not c:
        return await m.answer("Faol konkurs yo'q")
    w = await finish_contest(t, c.id)
    await m.answer(f"✅ Yakunlandi. G'oliblar: {w}")
