BOT_TYPES = {
    "game": {"name": "Game Bot", "emoji": "🎮", "slug": "game", "price": 7000,
             "tagline": "Mini o'yinlar, ballar, kunlik bonus va reyting"},
    "donate": {"name": "Donate Bot", "emoji": "🎁", "slug": "donate", "price": 9000,
               "tagline": "PUBG UC, Robux, Stars, Premium va Gifts do'koni"},
    "payment": {"name": "To'lov Bot", "emoji": "💳", "slug": "payment", "price": 8000,
                "tagline": "Hisobni to'ldirish va avtomatik to'lov tekshiruvi"},
    "contest": {"name": "Konkurs Bot", "emoji": "🏆", "slug": "contest", "price": 5000,
                "tagline": "Konkurslar, majburiy obuna va g'oliblarni aniqlash"},
    "cinema": {"name": "Kino Bot", "emoji": "🎬", "slug": "cinema", "price": 7000,
               "tagline": "Kino katalogi, qidiruv va sevimlilar"},
    "referral_stars": {"name": "Referal Stars Bot", "emoji": "⭐", "slug": "referral-stars", "price": 9000,
                       "tagline": "Referallar, Stars mukofotlari va reyting"},
    "sticker": {"name": "Stiker Bot", "emoji": "🎨", "slug": "sticker", "price": 5000,
                "tagline": "Rasm va matndan stiker to'plamlari"},
    "ai": {"name": "AI Yordamchi Bot", "emoji": "🤖", "slug": "ai", "price": 9000,
           "tagline": "Suhbat, matn, tarjima va rasm tahlili"},
    "smm": {"name": "SMM Bot", "emoji": "📱", "slug": "smm", "price": 9000,
            "tagline": "SMM xizmatlari, buyurtmalar va API integratsiya"},
    "builder": {"name": "Oddiy Bot Konstruktor", "emoji": "🛠", "slug": "builder", "price": 5000,
                "tagline": "Start xabar, tugmalar, menyular va avtojavoblar"},
}
TYPE_ORDER = list(BOT_TYPES.keys())
SLUG_TO_TYPE = {v["slug"]: k for k, v in BOT_TYPES.items()}
TYPE_TO_SLUG = {k: v["slug"] for k, v in BOT_TYPES.items()}
APP_SLUGS = ["maker", "admin"] + [v["slug"] for v in BOT_TYPES.values()]

DEFAULT_SETTINGS = {
    "trial_days": 7,
    "default_referral_percent": 20,
    "referral_hold_hours": 24,
    "maintenance_mode": False,
    "maintenance_text": "🛠 Texnik ish olib borilmoqda. Tez orada qaytamiz.",
    "star_rate_som": 180,
    "subscription_days": 30,
    "topup_packages": [
        {"som": 10000, "bonus": 0, "stars": 60, "label": "10 000 so'm"},
        {"som": 20000, "bonus": 1000, "stars": 115, "label": "20 000 so'm + 1 000 bonus"},
        {"som": 50000, "bonus": 3000, "stars": 285, "label": "50 000 so'm + 3 000 bonus"},
        {"som": 100000, "bonus": 8000, "stars": 565, "label": "100 000 so'm + 8 000 bonus"},
    ],
}

SMM_CATEGORIES = [
    "Instagram", "Telegram", "TikTok", "YouTube",
    "Telegram Premium", "Telegram Stars", "Telegram Gifts", "NFT", "Username",
]

MAKER_SCOPE = "maker"
