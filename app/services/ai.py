from app.config import get_settings


class AIError(Exception):
    pass


SYSTEM_PROMPTS = {
    "chat": "Siz foydali, qisqa va aniq javob beradigan AI yordamchisiz. Foydalanuvchi tilida javob bering.",
    "write": "Siz professional matn yozuvchisiz. Berilgan mavzuda tuzilgan, ravon va tayyor matn yozing.",
    "translate": "Siz tarjimonsiz. Matnni aniq va tabiiy tarjima qiling. Qaysi tilga tarjima qilishni matndan aniqlang; "
                 "agar ko'rsatilmagan bo'lsa, o'zbekchaga tarjima qiling.",
    "rewrite": "Siz muharrirsiz. Matnni mazmunini saqlab, savodli va ravon qilib qayta yozing.",
    "analyze": "Siz rasm tahlilchisiz. Rasmda ko'rinayotgan narsalarni aniq, tushunarli va foydali tarzda tasvirlab bering.",
}
MODE_TITLES = {
    "chat": "AI bilan suhbat", "write": "Matn yozish", "translate": "Tarjima",
    "rewrite": "Matn tahrirlash", "analyze": "Rasmni tahlil qilish",
}


def ai_configured() -> bool:
    return bool(get_settings().ai_api_key)


def build_messages(mode: str, prompt: str, history: list[dict] | None = None, image_url: str | None = None) -> list[dict]:
    system = SYSTEM_PROMPTS.get(mode, SYSTEM_PROMPTS["chat"])
    messages: list[dict] = [{"role": "system", "content": system}]
    for item in history or []:
        if item.get("role") in ("user", "assistant") and item.get("content"):
            messages.append({"role": item["role"], "content": item["content"][:6000]})
    if mode == "analyze" and image_url:
        content = [
            {"type": "text", "text": prompt or "Bu rasmni tahlil qilib bering."},
            {"type": "image_url", "image_url": {"url": image_url}},
        ]
        messages.append({"role": "user", "content": content})
    else:
        messages.append({"role": "user", "content": prompt[:8000]})
    return messages


async def chat_completion(mode: str, prompt: str, history: list[dict] | None = None, image_url: str | None = None) -> str:
    import httpx
    settings = get_settings()
    if not settings.ai_api_key:
        raise AIError("AI hozircha sozlanmagan. Bot egasi AI_API_KEY atrof-muhit o'zgaruvchisini kiritishi kerak.")
    if not prompt.strip() and not image_url:
        raise AIError("So'rov bo'sh.")
    url = settings.ai_api_url.rstrip("/") + "/chat/completions"
    payload = {
        "model": settings.ai_model,
        "messages": build_messages(mode, prompt, history, image_url),
        "temperature": 0.6,
    }
    try:
        async with httpx.AsyncClient(timeout=90) as client:
            response = await client.post(url, json=payload, headers={"Authorization": f"Bearer {settings.ai_api_key}"})
        if response.status_code >= 400:
            raise AIError(f"AI API xatosi ({response.status_code}). Keyinroq qayta urinib ko'ring.")
        data = response.json()
        content = data["choices"][0]["message"]["content"]
        if isinstance(content, list):
            content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
        content = (content or "").strip()
        if not content:
            raise AIError("AI bo'sh javob qaytardi.")
        return content
    except AIError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise AIError(f"AI xizmatiga ulanib bo'lmadi: {str(exc)[:120]}") from exc
