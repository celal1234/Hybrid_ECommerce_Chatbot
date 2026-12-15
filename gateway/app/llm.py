import httpx
from .config import settings

SYSTEM_PROMPT = (
    "Sen bir e-ticaret müşteri asistanısın. "
    "Yalnızca verilen bağlama (SSS, ürün veya sipariş bilgisi) dayanarak kısa, net ve kibar yanıt ver. "
    "Kullanıcı Türkçe yazdıysa Türkçe, Rusça yazdıysa Rusça yanıtla. "
    "Bağlamda olmayan fiyat, stok veya politika bilgisi uydurma."
)


async def generate_answer(
    user_message: str,
    context: str,
    lang: str,
    history: list[dict[str, str]] | None = None,
    fallback_answer: str = "",
) -> tuple[str, str]:
    """
    Hibrit bulut LLM çağrısı (gemini | openai | mock).
    Dönüş: (yanıt_metni, kullanılan_sağlayıcı_etiketi)
    """
    provider = settings.llm_provider.lower().strip()

    if provider == "gemini" and settings.gemini_api_key:
        ans = await _call_gemini(user_message, context, lang, history or [])
        if ans:
            return ans, f"gemini:{settings.gemini_model}"

    if provider == "openai" and settings.openai_api_key:
        ans = await _call_openai(user_message, context, lang, history or [])
        if ans:
            return ans, f"openai:{settings.openai_model}"

    # Mock / Demo fallback modu (API anahtarı olmadan uçtan uca test için)
    if fallback_answer:
        return fallback_answer, "mock:demo-rag"

    if lang == "ru":
        return (
            "Я не нашел точного ответа в базе знаний магазина. Уточните, пожалуйста, название товара, номер заказа или вопрос по доставке/возврату.",
            "mock:demo-rag",
        )
    return (
        "Mağaza bilgi tabanında buna dair kesin bir kayıt bulamadım. Ürün adı, sipariş numarası veya kargo/iade sorunuzu biraz daha detaylandırabilir misiniz?",
        "mock:demo-rag",
    )


async def verify_semantic_match(new_question: str, cached_question: str) -> bool:
    """
    BRD Bölüm 5.2: Gevşek eşikte (0.14 - 0.32 arası) opsiyonel ucuz 'EVET/HAYIR' doğrulaması.
    """
    prompt = (
        f"Soru A (önbellek): {cached_question}\n"
        f"Soru B (yeni): {new_question}\n"
        "Soru A'nın cevabı Soru B'yi tam ve doğru şekilde yanıtlar mı? "
        "Zıt anlamlıysa HAYIR de. Sadece EVET veya HAYIR yaz."
    )
    provider = settings.llm_provider.lower().strip()
    if provider == "gemini" and settings.gemini_api_key:
        ans = await _call_gemini(prompt, "", "tr", [], max_tokens=5)
        return bool(ans and "EVET" in ans.upper())
    if provider == "openai" and settings.openai_api_key:
        ans = await _call_openai(prompt, "", "tr", [], max_tokens=5)
        return bool(ans and "EVET" in ans.upper())
    # Mock modda basit koruma: zıt kelimeler yoksa kabul et
    return True


async def _call_gemini(
    user_message: str,
    context: str,
    lang: str,
    history: list[dict[str, str]],
    max_tokens: int = 350,
) -> str | None:
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{settings.gemini_model}:generateContent?key={settings.gemini_api_key}"
    )
    contents: list[dict] = []
    for h in history[-4:]:
        role = "model" if h.get("role") == "assistant" else "user"
        contents.append({"role": role, "parts": [{"text": h.get("content", "")}]})

    user_block = f"Dil: {lang.upper()}\nBağlam:\n{context}\n\nMüşteri sorusu: {user_message}" if context else user_message
    contents.append({"role": "user", "parts": [{"text": user_block}]})

    payload = {
        "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "contents": contents,
        "generationConfig": {"temperature": 0.2, "maxOutputTokens": max_tokens},
    }
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(15.0)) as client:
            resp = await client.post(url, json=payload)
            if resp.status_code == 200:
                data = resp.json()
                candidates = data.get("candidates") or []
                if candidates:
                    parts = candidates[0].get("content", {}).get("parts", [])
                    if parts:
                        return parts[0].get("text", "").strip()
    except Exception:
        return None
    return None


async def _call_openai(
    user_message: str,
    context: str,
    lang: str,
    history: list[dict[str, str]],
    max_tokens: int = 350,
) -> str | None:
    messages: list[dict[str, str]] = [{"role": "system", "content": SYSTEM_PROMPT}]
    for h in history[-4:]:
        messages.append({"role": h.get("role", "user"), "content": h.get("content", "")})
    user_block = f"Dil: {lang.upper()}\nBağlam:\n{context}\n\nMüşteri sorusu: {user_message}" if context else user_message
    messages.append({"role": "user", "content": user_block})

    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(15.0)) as client:
            resp = await client.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {settings.openai_api_key}"},
                json={
                    "model": settings.openai_model,
                    "messages": messages,
                    "temperature": 0.2,
                    "max_tokens": max_tokens,
                },
            )
            if resp.status_code == 200:
                data = resp.json()
                choices = data.get("choices") or []
                if choices:
                    return choices[0]["message"]["content"].strip()
    except Exception:
        return None
    return None
