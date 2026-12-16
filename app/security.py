import hashlib, hmac, json, logging, re, time
from urllib.parse import parse_qsl
from cryptography.fernet import Fernet
from . import config as C

_f = None
def fernet():
    global _f
    if _f is None:
        _f = Fernet(C.ENC_KEY.encode())
    return _f

def enc(s: str) -> str:
    return fernet().encrypt(s.encode()).decode()

def dec(s: str) -> str:
    return fernet().decrypt(s.encode()).decode()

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
    return hashlib.sha256(("tok" + C.BOT_TOKEN + C.ENC_KEY).encode()).digest()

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
