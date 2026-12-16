"""ISMOIL BOT MAKER asosiy boti: chat orqali ham bot yaratish/boshqarish mumkin, Mini App ixtiyoriy."""
import html
from aiogram import Router, F
from aiogram.filters import Command, CommandStart
from aiogram.types import Message, InlineKeyboardMarkup, InlineKeyboardButton as IB, WebAppInfo
from sqlalchemy import select
from .db import SessionLocal
from .models import *
from . import services as S, config as C, security
from .botfactory import get_main

router = Router()
esc = S.esc

def app_kb(extra=None):
    rows = [[IB(text="🚀 Mini App", web_app=WebAppInfo(url=C.BASE + "/"))]]
    return InlineKeyboardMarkup(inline_keyboard=rows + (extra or []))

async def gate(m: Message, s):
    """Platforma majburiy obuna kanali (ixtiyoriy, admin belgilaydi). Kanalga avtomatik post yuborilmaydi."""
    ch = await S.get_setting(s, "ch_sub")
    if not ch:
        return True
    try:
        mem = await get_main().get_chat_member(ch, m.from_user.id)
        if mem.status in ("member", "administrator", "creator"):
            return True
    except Exception:
        return True
    link = await S.get_setting(s, "ch_sub_link", "")
    rows = ([[IB(text="📢 Kanalga qo'shilish", url=link)]] if link.startswith("http") else [])
    await m.answer("🔒 Botdan foydalanish uchun kanalga obuna bo'ling, so'ng /start bosing.", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows) if rows else None)
    return False

@router.message(CommandStart())
async def start(m: Message, command):
    async with SessionLocal() as s:
        ref = None
        a = command.args or ""
        if a.startswith("ref") and a[3:].isdigit():
            ref = int(a[3:])
        u = await S.ensure_user(s, m.from_user.id, m.from_user.full_name, m.from_user.username, ref)
        await s.commit()
        if u.banned or not await gate(m, s):
            return
    me = await get_main().get_me()
    await m.answer("👋 <b>ISMOIL BOT MAKER</b>\nO'z Telegram botingizni yarating: Konkurs, Donate, Stars, SMM, Kino.\n\n"
                   "📱 Mini App orqali yoki chatda:\n/newbot — bot yaratish\n/mybots — botlarim\n/wallet — hamyon\n/pay ID — obuna to'lash\n/ref — referal havola\n/help",
                   reply_markup=app_kb())

@router.message(Command("help"))
async def help_(m: Message):
    await m.answer("/newbot tur TOKEN — masalan: <code>/newbot kino 123:ABC</code>\nTurlar: konkurs, donate, stars, smm, kino\n/mybots, /wallet, /pay ID, /ref")

TYPE_ALIAS = {"konkurs": "contest", "donate": "donate", "stars": "stars", "smm": "smm", "kino": "movie"}

@router.message(Command("newbot"))
async def newbot(m: Message):
    a = (m.text or "").split()
    if len(a) != 3 or a[1].lower() not in TYPE_ALIAS:
        return await m.answer("Foydalanish: <code>/newbot tur TOKEN</code>\nTurlar: konkurs, donate, stars, smm, kino")
    try:
        await m.delete()  # token chatda qolmasin
    except Exception:
        pass
    async with SessionLocal() as s:
        u = await S.ensure_user(s, m.from_user.id, m.from_user.full_name, m.from_user.username)
        if u.banned or not await gate(m, s):
            return
        try:
            t = await S.create_bot(s, m.from_user.id, TYPE_ALIAS[a[1].lower()], a[2])
        except ValueError as e:
            return await m.answer(f"❌ {esc(e)}")
    await m.answer(f"✅ Bot yaratildi: @{t.username}\n🎁 {C.TRIAL_DAYS} kunlik bepul sinov boshlandi.\nBotingizga kirib /admin yuboring.")

@router.message(Command("mybots"))
async def mybots(m: Message):
    async with SessionLocal() as s:
        bs = (await s.execute(select(TBot).where(TBot.owner_id == m.from_user.id))).scalars().all()
        pr = await S.prices(s)
    if not bs:
        return await m.answer("Sizda bot yo'q. /newbot")
    await m.answer("\n\n".join(f"#{b.id} @{b.username} — {C.TYPES[b.type]['name']}\nHolat: {b.status} · Tugash: {b.expires:%d.%m.%Y} ({S.days_left(b)} kun)\nOylik: {pr[b.type]:,} so'm" for b in bs))

@router.message(Command("wallet"))
async def wallet(m: Message):
    async with SessionLocal() as s:
        u = await S.ensure_user(s, m.from_user.id, m.from_user.full_name, m.from_user.username)
        await s.commit()
    await m.answer(f"💰 Hamyon: {u.balance:,} so'm\n💸 Referal daromad: {u.earn:,} so'm\n\nTo'ldirish uchun Mini App → Hamyon.", reply_markup=app_kb())

@router.message(Command("pay"))
async def pay(m: Message):
    a = (m.text or "").split()
    if len(a) < 2 or not a[1].isdigit():
        return await m.answer("/pay bot_ID [promo]")
    async with SessionLocal() as s:
        u = await S.ensure_user(s, m.from_user.id, m.from_user.full_name, m.from_user.username)
        t = await s.get(TBot, int(a[1]))
        if not t or t.owner_id != u.id:
            return await m.answer("Bot topilmadi")
        try:
            p = await S.pay_from_wallet(s, u, t, a[2] if len(a) > 2 else "")
        except ValueError as e:
            return await m.answer(f"❌ {esc(e)}")
    await m.answer(f"✅ To'landi: {p.amount:,} so'm. Yangi muddat: {t.expires:%d.%m.%Y}")

@router.message(Command("ref"))
async def ref(m: Message):
    me = await get_main().get_me()
    await m.answer(f"👥 Referal havolangiz:\nhttps://t.me/{me.username}?start=ref{m.from_user.id}")

@router.message(Command("admin"))
async def admin(m: Message):
    async with SessionLocal() as s:
        ok = await S.is_admin(s, m.from_user.id)
    if not ok:
        return  # oddiy foydalanuvchidan yashirin
    url = f"{C.BASE}/admin?t={security.sign_token(m.from_user.id)}"
    await m.answer("🛠 <b>Admin panel</b>", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[IB(text="🛠 Admin Mini App", web_app=WebAppInfo(url=url))]]))
