import json
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


class DemoStore:
    """
    Örnek TR/RU e-ticaret arka ucu.
    Ürün ve sipariş kartlarını LLM'e bırakmadan deterministik JSON olarak üretir.
    """

    def __init__(self) -> None:
        self.products: list[dict[str, Any]] = json.loads(
            (DATA_DIR / "products.json").read_text(encoding="utf-8")
        )
        self.orders: dict[str, dict[str, Any]] = json.loads(
            (DATA_DIR / "orders.json").read_text(encoding="utf-8")
        )
        self.faq_tr: list[dict[str, Any]] = json.loads(
            (DATA_DIR / "faq_tr.json").read_text(encoding="utf-8")
        )
        self.faq_ru: list[dict[str, Any]] = json.loads(
            (DATA_DIR / "faq_ru.json").read_text(encoding="utf-8")
        )

    def list_products(self) -> list[dict[str, Any]]:
        return self.products

    def update_price(self, sku: str, new_price_try: int) -> dict[str, Any] | None:
        for prod in self.products:
            if prod["id"].upper() == sku.upper():
                prod["price_try"] = int(new_price_try)
                return prod
        return None

    def search_products(self, query: str, lang: str, limit: int = 3) -> list[dict[str, Any]]:
        q = query.lower()
        scored: list[tuple[int, dict[str, Any]]] = []
        for p in self.products:
            score = 0
            tags = p["tags_ru"] if lang == "ru" else p["tags_tr"]
            name = (p["name_ru"] if lang == "ru" else p["name_tr"]).lower()
            desc = (p["desc_ru"] if lang == "ru" else p["desc_tr"]).lower()

            for tag in tags:
                t = tag.lower()
                if t in q or any(tok in t for tok in q.split() if len(tok) >= 3):
                    score += 3
            for tok in q.split():
                if len(tok) < 3:
                    continue
                if tok in name:
                    score += 4
                if tok in desc:
                    score += 2
            if score > 0:
                scored.append((score, p))

        scored.sort(key=lambda item: item[0], reverse=True)
        return [item[1] for item in scored[:limit]]

    def format_product_cards(self, products: list[dict[str, Any]], lang: str) -> list[dict[str, Any]]:
        cards: list[dict[str, Any]] = []
        for p in products:
            cards.append(
                {
                    "type": "product_card",
                    "sku": p["id"],
                    "title": p["name_ru"] if lang == "ru" else p["name_tr"],
                    "description": p["desc_ru"] if lang == "ru" else p["desc_tr"],
                    "price_try": p["price_try"],
                    "stock": p["stock"],
                    "sizes": p["sizes"],
                    "rating": p["rating"],
                    "badge": p["badge_ru"] if lang == "ru" else p["badge_tr"],
                }
            )
        return cards

    def get_order_card(self, order_id: str, lang: str) -> dict[str, Any] | None:
        order = self.orders.get(order_id.upper())
        if not order:
            return None
        return {
            "type": "order_card",
            "order_id": order["order_id"],
            "status": order["status_ru"] if lang == "ru" else order["status_tr"],
            "carrier": order["carrier"],
            "tracking_no": order["tracking_no"],
            "eta": order["eta_ru"] if lang == "ru" else order["eta_tr"],
            "total_try": order["total_try"],
            "items": [
                {
                    "sku": it["sku"],
                    "name": it["name_ru"] if lang == "ru" else it["name_tr"],
                    "qty": it["qty"],
                    "price_try": it["price_try"],
                }
                for it in order["items"]
            ],
        }

    def search_faq(self, query: str, lang: str) -> dict[str, Any] | None:
        faqs = self.faq_ru if lang == "ru" else self.faq_tr
        q = query.lower()
        best_score = 0
        best_item: dict[str, Any] | None = None
        for item in faqs:
            score = 0
            for kw in item["keywords"]:
                if kw.lower() in q:
                    score += 3
            for tok in q.split():
                if len(tok) >= 3 and tok in item["question"].lower():
                    score += 1
            if score > best_score:
                best_score = score
                best_item = item
        return best_item if best_score >= 2 else None


store = DemoStore()
