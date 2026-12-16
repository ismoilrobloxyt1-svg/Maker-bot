import base64, hashlib, hmac, json, logging, re, time
from urllib.parse import parse_qsl
from cryptography.fernet import Fernet, InvalidToken
from . import config as C

class ConfigError(RuntimeError):
    pass

def _fernet_key() -> bytes:
    """To'g'ri Fernet kaliti (44 belgi) bo'lsa o'zgarishsiz ishlatiladi (eski ma'lumotlar buzilmaydi).
    Aks holda ixtiyoriy uzun matndan SHA-256 orqali barqaror kalit hosil qilinadi."""
    raw = C.ENC_KEY
    if not raw:
        raise ConfigError("ENCRYPTION_KEY o'rnatilmagan")
    try:
        if len(raw) == 44 and len(base64.urlsafe_b64decode(raw.encode())) == 32:
            return raw.encode()
    except Exception:
        pass
    if len(raw) < 16:
        raise ConfigError("ENCRYPTION_KEY juda qisqa (kamida 16 belgi)")
    return base64.urlsafe_b64encode(hashlib.sha256(("ismoil-bot-maker|" + raw).encode()).digest())

_f = None
def fernet():
    global _f
    if _f is None:
        _f = Fernet(_fernet_key())
    return _f

def key_fingerprint() -> str:
    return hashlib.sha256(b"fp|" + _fernet_key()).hexdigest()[:24]

def enc(s: str) -> str:
    return fernet().encrypt(s.encode()).decode()

def dec(s: str) -> str:
    try:
        return fernet().decrypt(s.encode()).decode()
    except InvalidToken:
        raise ValueError("ENCRYPTION_KEY o'zgargan: saqlangan bot tokenlarini ochib bo'lmadi")

def check_config():
    """Majburiy sozlamalarni tekshiradi. Qaytaradi: [(o'zgaruvchi, muammo va yechim), ...]"""
    p = []
    if not re.fullmatch(r"\d{6,}:[A-Za-z0-9_-]{30,}", C.BOT_TOKEN or ""):
        p.append(("BOT_TOKEN", "Yo'q yoki noto'g'ri. @BotFather bergan to'liq tokenni kiriting (123456:ABC...)."))
    if not (C.BASE or "").startswith("https://"):
        why = "Namunaviy qiymat (your-app...) qoldirilgan. Variables'dan WEBHOOK_BASE_URL ni O'CHIRING — Railway domenini o'zi aniqlaydi — yoki haqiqiy domenni yozing." if C.BASE_PLACEHOLDER else "Domen topilmadi. Railway → Settings → Networking → Generate Domain bosing (WEBHOOK_BASE_URL kiritish shart emas)."
        p.append(("WEBHOOK_BASE_URL", why))
    if not C.ENC_KEY:
        p.append(("ENCRYPTION_KEY", "O'rnatilmagan. Railway → Variables'ga kamida 32 belgili tasodifiy matn kiriting (pastdagi yo'riqnomaga qarang)."))
    elif len(C.ENC_KEY) < 16:
        p.append(("ENCRYPTION_KEY", "Juda qisqa. Kamida 16 (tavsiya: 32+) belgi bo'lsin."))
    if C.ON_RAILWAY and not C.RAW_DB:
        p.append(("DATABASE_URL", "Yo'q. Railway'da PostgreSQL qo'shing va Variables → Add Reference orqali Postgres'dagi DATABASE_URL ni ulang (aks holda ma'lumotlar yo'qoladi)."))
    return p

def sha(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()

def verify_init(init: str, token: str, max_age: int = 86400):
    """Telegram Mini App initData ni server tomonida tekshirish."""
    try:
        d = dict(parse_qsl(init, keep_blank_values=True))
        h = d.pop("hash", None)
        if not h:
            return None
        check = "\n".join(f"{k}={v}" for k, v in sorted(d.items()))
        secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(hmac.new(secret, check.encode(), hashlib.sha256).hexdigest(), h):
            return None
        if time.time() - int(d.get("auth_date", 0)) > max_age:
            return None
        return json.loads(d["user"])
    except Exception:
        return None

def _key():
    return hashlib.sha256(("tok" + C.BOT_TOKEN + C.ENC_KEY).encode()).digest()  # ENC_KEY mavjudligi check_config da tekshiriladi

def sign_token(uid: int, ttl: int = 6 * 3600) -> str:
    exp = int(time.time()) + ttl
    p = f"{uid}.{exp}"
    return p + "." + hmac.new(_key(), p.encode(), hashlib.sha256).hexdigest()[:32]

def verify_token(t: str):
    try:
        uid, exp, sig = t.split(".")
        good = hmac.new(_key(), f"{uid}.{exp}".encode(), hashlib.sha256).hexdigest()[:32]
        if hmac.compare_digest(sig, good) and int(exp) > time.time():
            return int(uid)
    except Exception:
        pass
    return None

def hook_secret(name: str) -> str:
    return hmac.new(_key(), name.encode(), hashlib.sha256).hexdigest()[:40]

class _Mask(logging.Filter):
    rx = re.compile(r"\d{6,}:[A-Za-z0-9_-]{30,}")
    def filter(self, r):
        r.msg = self.rx.sub("[TOKEN]", str(r.msg))
        if r.args:
            r.args = tuple(self.rx.sub("[TOKEN]", str(a)) if isinstance(a, str) else a for a in (r.args if isinstance(r.args, tuple) else (r.args,)))
        return True

def install_log_mask():
    for h in logging.getLogger().handlers:
        h.addFilter(_Mask())
    logging.getLogger("uvicorn.access").addFilter(_Mask())
    logging.getLogger("httpx").setLevel(logging.WARNING)
