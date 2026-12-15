from dataclasses import dataclass

PERSONAL_HINTS_TR = (
    "siparişim",
    "siparisim",
    "kargom nerede",
    "sipariş durumu",
    "siparis durumu",
    "hesabım",
    "hesabim",
    "bakiyem",
    "faturam",
    "iadem ne oldu",
)

PERSONAL_HINTS_RU = (
    "мой заказ",
    "где заказ",
    "статус заказа",
    "мой баланс",
    "мой аккаунт",
    "мой счет",
    "где посылка",
    "посылка",
)

LIVE_HINTS_TR = ("stokta var mı", "stok durumu", "güncel fiyat", "şu an fiyatı", "kaç lira", "ne kadar")
LIVE_HINTS_RU = ("в наличии", "актуальная цена", "сколько стоит", "есть ли размер")


@dataclass
class GateDecision:
    cacheable: bool
    bypass_reason: str | None  # None | BYPASS_MULTI_TURN | BYPASS_PERSONAL
    category_hint: str  # personal | live_product | general


def evaluate_eligibility(text: str, turn: int, has_pii: bool, order_id: str | None) -> GateDecision:
    """
    BRD Bölüm 1.2 Uygunluk Kapısı:
    - Kişisel veri / sipariş takibi -> kesin BYPASS_PERSONAL
    - 2. tur ve sonrası takip mesajı -> kesin BYPASS_MULTI_TURN (yalnızca ilk tur önbelleklenir)
    - Canlı fiyat/stok -> kısa TTL ile önbelleklenebilir (webhook ile temizlenir)
    """
    lower = text.lower()

    if order_id or has_pii or any(h in lower for h in PERSONAL_HINTS_TR) or any(h in lower for h in PERSONAL_HINTS_RU):
        return GateDecision(cacheable=False, bypass_reason="BYPASS_PERSONAL", category_hint="personal")

    if turn > 1:
        return GateDecision(cacheable=False, bypass_reason="BYPASS_MULTI_TURN", category_hint="general")

    if any(h in lower for h in LIVE_HINTS_TR) or any(h in lower for h in LIVE_HINTS_RU):
        return GateDecision(cacheable=True, bypass_reason=None, category_hint="live_product")

    return GateDecision(cacheable=True, bypass_reason=None, category_hint="general")
