import os

def env(k, d=""):
    v = (os.getenv(k) or d).strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":  # Railway'ga qo'shtirnoq bilan kiritilgan qiymatlar
        v = v[1:-1].strip()
    return v

BOT_TOKEN = env("BOT_TOKEN")
ADMIN_IDS = {int(x) for x in env("ADMIN_IDS").replace(" ", "").split(",") if x.lstrip("-").isdigit()}
def _placeholder(u):
    h = u.lower()
    return any(x in h for x in ("your-app", "your-domain", "yourdomain", "xxxx", "example.com", "example.org", "<", "ilova-nomi", "sizning"))

_raw_base = env("WEBHOOK_BASE_URL")
_auto = env("RAILWAY_PUBLIC_DOMAIN") or env("RAILWAY_STATIC_URL")
BASE_PLACEHOLDER = bool(_raw_base and _placeholder(_raw_base))
if _raw_base and not BASE_PLACEHOLDER:
    BASE, BASE_SOURCE = _raw_base, "WEBHOOK_BASE_URL"
elif _auto:  # Railway haqiqiy domenni o'zi beradi — namunaviy qiymat e'tiborga olinmaydi
    BASE, BASE_SOURCE = _auto, "Railway avtomatik domeni"
else:
    BASE, BASE_SOURCE = "", ""
def _origin(u):
    """Faqat https://domen qoldiriladi: oxiridagi '/', '/health', '/wh/main' kabi yo'llar webhook manzilini buzmasin."""
    from urllib.parse import urlsplit
    sp = urlsplit(u if "://" in u else "https://" + u)
    host = sp.netloc.strip()
    if not host:
        return ""
    scheme = "http" if host.startswith(("localhost", "127.0.0.1")) else "https"
    return f"{scheme}://{host}"

BASE_RAW = BASE
BASE = _origin(BASE) if BASE else ""
BASE_PATH_STRIPPED = bool(BASE_RAW) and __import__("urllib.parse", fromlist=["urlsplit"]).urlsplit(BASE_RAW if "://" in BASE_RAW else "https://" + BASE_RAW).path not in ("", "/")
APP_NAME = "ismoil-bot-maker"
BUILD = {"commit": env("RAILWAY_GIT_COMMIT_SHA")[:8], "branch": env("RAILWAY_GIT_BRANCH"), "repo": env("RAILWAY_GIT_REPO_NAME"),
         "service": env("RAILWAY_SERVICE_NAME"), "env": env("RAILWAY_ENVIRONMENT_NAME")}
ON_RAILWAY = bool(env("RAILWAY_ENVIRONMENT") or env("RAILWAY_PROJECT_ID"))
ENC_KEY = env("ENCRYPTION_KEY")
CARD = env("PAYMENT_CARD", "Admin bilan bog'laning")
TRIAL_DAYS = 7
PRICE_MIN, PRICE_MAX = 1000, 10000

RAW_DB = env("DATABASE_URL")
DB_CONNECT_ARGS = {}

def _norm_db(u):
    if not u:
        return "sqlite+aiosqlite:///./dev.db"
    for old in ("postgres://", "postgresql://"):
        if u.startswith(old):
            u = "postgresql+asyncpg://" + u[len(old):]
    if u.startswith("postgresql+asyncpg://") and "?" in u:  # asyncpg sslmode parametrini tanimaydi
        from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
        sp = urlsplit(u)
        q = dict(parse_qsl(sp.query))
        mode = q.pop("sslmode", None) or q.pop("ssl", None)
        if mode in ("require", "verify-ca", "verify-full", "true", "1"):
            DB_CONNECT_ARGS["ssl"] = True
        u = urlunsplit((sp.scheme, sp.netloc, sp.path, urlencode(q), sp.fragment))
    return u

DB_URL = _norm_db(RAW_DB)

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
