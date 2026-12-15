import re
from dataclasses import dataclass

EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
PHONE_RE = re.compile(r"(?:\+?90|\+?7|0)?\s*\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{2}[\s.-]?\d{2}")
TCKN_RE = re.compile(r"\b[1-9]\d{10}\b")
ORDER_RE = re.compile(r"\b(ORD-\d{4,8})\b", re.IGNORECASE)


@dataclass
class PIIScanResult:
    masked_text: str
    found_types: list[str]
    order_id: str | None


def scan_and_mask_pii(text: str) -> PIIScanResult:
    """
    KVKK / GDPR uyumu: Bulut LLM'e göndermeden önce kişisel verileri maskeler.
    Sipariş numarası varsa canlı sipariş API'sine iletilmek üzere ayrıca ayıklanır.
    """
    found: list[str] = []
    masked = text

    order_match = ORDER_RE.search(masked)
    order_id = order_match.group(1).upper() if order_match else None

    if EMAIL_RE.search(masked):
        found.append("email")
        masked = EMAIL_RE.sub("[EPOSTA]", masked)

    if PHONE_RE.search(masked):
        found.append("phone")
        masked = PHONE_RE.sub("[TELEFON]", masked)

    if TCKN_RE.search(masked):
        found.append("national_id")
        masked = TCKN_RE.sub("[KIMLIK_NO]", masked)

    if order_id:
        found.append("order_id")
        masked = ORDER_RE.sub("[SIPARIS_NO]", masked)

    return PIIScanResult(masked_text=masked, found_types=found, order_id=order_id)
