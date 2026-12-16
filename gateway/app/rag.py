from dataclasses import dataclass
from typing import Any

import httpx

from .config import settings
from .llm import generate_answer
from .store import store


@dataclass
class OrchestratorResult:
    answer: str
    cards: list[dict[str, Any]]
    intent: str  # order | product | faq | general
    cache_category: str  # personal | product | faq | general
    provider: str


async def run_orchestrator(
    masked_message: str,
    raw_message: str,
    lang: str,
    order_id: str | None,
    history: list[dict[str, str]],
) -> OrchestratorResult:
    """
    Orkestrasyon katmanı:
    - ORCHESTRATOR=dify ise Dify Chatflow API'sine köprü kurar.
    - Varsayılan 'builtin' modda hafif niyet sınıflandırma + RAG + deterministik JSON kart üretir.
    """
    # 1. Canlı sipariş sorgusu (deterministik order_card + kesin BYPASS)
    if order_id:
        card = store.get_order_card(order_id, lang)
        if card:
            if lang == "ru":
                text = f"Заказ {order_id}: статус «{card['status']}». Доставка: {card['carrier']} ({card['eta']})."
            else:
                text = f"{order_id} numaralı siparişiniz şu an «{card['status']}» durumunda. Kargo: {card['carrier']} ({card['eta']})."
            return OrchestratorResult(
                answer=text,
                cards=[card],
                intent="order",
                cache_category="personal",
                provider="store:live-api",
            )
        not_found = (
            f"Заказ {order_id} не найден. Проверьте номер заказа (например, ORD-1001 или ORD-1002)."
            if lang == "ru"
            else f"{order_id} numaralı sipariş bulunamadı. Lütfen sipariş numaranızı kontrol edin (örnek: ORD-1001 veya ORD-1002)."
        )
        return OrchestratorResult(
            answer=not_found,
            cards=[],
            intent="order",
            cache_category="personal",
            provider="store:live-api",
        )

    # Opsiyonel Dify Chatflow köprüsü (ürün eşleşirse deterministik JSON kartları da ekler)
    if settings.orchestrator == "dify" and settings.dify_api_key:
        matched_products = store.search_products(raw_message, lang, limit=3)
        cards = store.format_product_cards(matched_products, lang) if matched_products else []
        dify_ans = await _call_dify(masked_message)
        if dify_ans:
            return OrchestratorResult(
                answer=dify_ans,
                cards=cards,
                intent="product" if cards else "faq",
                cache_category="product" if cards else "faq",
                provider="dify:chatflow",
            )

    # 2. Ürün arama (deterministik product_card)
    products = store.search_products(raw_message, lang, limit=3)
    if products:
        cards = store.format_product_cards(products, lang)
        ctx_lines = [
            f"- {c['title']} | {c['price_try']} TL | Stok: {c['stock']} | Bedenler: {c['sizes']}"
            for c in cards
        ]
        context = "Mağaza Ürün Kataloğu:\n" + "\n".join(ctx_lines)
        if lang == "ru":
            fallback = f"Найдено подходящих товаров: {len(cards)}. Актуальные цены, размеры и наличие показаны на карточках ниже."
        else:
            fallback = f"Aramanıza uygun {len(cards)} ürün buldum. Güncel fiyat, stok ve beden bilgilerini aşağıdaki ürün kartlarından inceleyebilirsiniz."
        answer, provider = await generate_answer(
            user_message=masked_message,
            context=context,
            lang=lang,
            history=history,
            fallback_answer=fallback,
        )
        return OrchestratorResult(
            answer=answer,
            cards=cards,
            intent="product",
            cache_category="product",
            provider=provider,
        )

    # 3. SSS / Politika RAG araması
    faq = store.search_faq(raw_message, lang)
    if faq:
        context = f"Soru: {faq['question']}\nResmi Politika Yanıtı: {faq['answer']}"
        answer, provider = await generate_answer(
            user_message=masked_message,
            context=context,
            lang=lang,
            history=history,
            fallback_answer=faq["answer"],
        )
        return OrchestratorResult(
            answer=answer,
            cards=[],
            intent="faq",
            cache_category="faq",
            provider=provider,
        )

    # 4. Çok turlu takip sorusu veya genel destek
    if history:
        context = "Önceki konuşma bağlamı mevcut. Kullanıcı önceki ürün veya konu hakkında takip sorusu soruyor."
        fallback = (
            "По вашему уточнению: наличие размеров и условия возврата (14 дней) действуют для всех показанных товаров. Нужен конкретный размер или помощь с заказом?"
            if lang == "ru"
            else "Önceki sorunuzla bağlantılı olarak: gösterilen tüm ürünlerde 14 gün ücretsiz iade ve değişim geçerlidir. Belirli bir numara veya sipariş için yardımcı olmamı ister misiniz?"
        )
    else:
        context = ""
        fallback = ""

    answer, provider = await generate_answer(
        user_message=masked_message,
        context=context,
        lang=lang,
        history=history,
        fallback_answer=fallback,
    )
    return OrchestratorResult(
        answer=answer,
        cards=[],
        intent="general",
        cache_category="faq",
        provider=provider,
    )


async def _call_dify(query: str) -> str | None:
    base = settings.dify_api_url.rstrip("/")
    if not base.endswith("/v1"):
        base = f"{base}/v1"
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(25.0)) as client:
            resp = await client.post(
                f"{base}/chat-messages",
                headers={"Authorization": f"Bearer {settings.dify_api_key}"},
                json={
                    "inputs": {},
                    "query": query,
                    "response_mode": "blocking",
                    "user": "demo-chatbot-web",
                },
            )
            if resp.status_code == 200:
                return resp.json().get("answer")
    except Exception:
        return None
    return None
