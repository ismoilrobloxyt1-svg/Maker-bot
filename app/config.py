import os

def env(k, d=""):
    return os.getenv(k, d).strip()

BOT_TOKEN = env("BOT_TOKEN")
ADMIN_IDS = {int(x) for x in env("ADMIN_IDS").replace(" ", "").split(",") if x.lstrip("-").isdigit()}
BASE = env("WEBHOOK_BASE_URL").rstrip("/")
ENC_KEY = env("ENCRYPTION_KEY")
CARD = env("PAYMENT_CARD", "Admin bilan bog'laning")
TRIAL_DAYS = 7
PRICE_MIN, PRICE_MAX = 1000, 10000

_db = env("DATABASE_URL", "sqlite+aiosqlite:///./dev.db")
if _db.startswith("postgres://"):
    _db = _db.replace("postgres://", "postgresql+asyncpg://", 1)
elif _db.startswith("postgresql://"):
    _db = _db.replace("postgresql://", "postgresql+asyncpg://", 1)
DB_URL = _db

TYPES = {
    "contest": {"name": "Konkurs bot", "emoji": "🎁", "price": 2000, "desc": "Konkurs, referal, majburiy obuna, g'oliblarni tasodifiy aniqlash"},
    "donate": {"name": "Donate bot", "emoji": "💎", "price": 5000, "desc": "PUBG UC, Roblox va boshqa mahsulotlar, balans, buyurtmalar, chek"},
    "stars": {"name": "Stars ishlash bot", "emoji": "⭐", "price": 3000, "desc": "Vazifalar, kunlik bonus, referal, reyting, Stars'ga almashtirish"},
    "smm": {"name": "SMM bot", "emoji": "📈", "price": 7000, "desc": "Nakrutka, Stars, Premium, Gift/NFT do'koni va ijara"},
    "movie": {"name": "Kino bot", "emoji": "🎬", "price": 4000, "desc": "Katalog, qidiruv, janrlar, sevimlilar, statistika"},
}
SEED_CATS = {
    "donate": ["PUBG UC", "Roblox", "Free Fire", "Boshqa"],
    "smm": ["Instagram nakrutka", "Telegram nakrutka", "TikTok nakrutka", "YouTube nakrutka",
            "Telegram Stars", "Telegram Premium", "Telegram raqamlari", "Username ijarasi"],
}
PERM_SECTIONS = ["dashboard", "bots", "users", "payments", "withdrawals", "orders",
                 "promos", "channels", "broadcast", "prices", "admins", "stats"]
