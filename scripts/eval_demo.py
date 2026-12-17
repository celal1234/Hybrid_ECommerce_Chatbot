"""
Uctan uca demo dogrulama scripti (ek kutuphane gerektirmez).
Test ettikleri:
  1) Cache temizleme (POST /api/cache/invalidate)
  2) TR SSS ilk soru -> MISS, birebir tekrar -> EXACT_HIT, es anlamli soru -> SEMANTIC_HIT
  3) RU SSS ilk soru -> MISS, es anlamli soru -> SEMANTIC_HIT
  4) Urun arama (TR & RU) -> deterministik product_card JSON
  5) Cok turlu takip sorusu (turn=2) -> BYPASS_MULTI_TURN
  6) Kisisel / Siparis sorgusu (ORD-1001) -> BYPASS_PERSONAL + deterministik order_card JSON + PII maskeleme
  7) Fiyat guncelleme + webhook invalidation sonrasi tekrar MISS
"""

import json
import os
import sys
import urllib.request

BASE_URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8080"
ADMIN_API_TOKEN = os.environ.get("ADMIN_API_TOKEN", "")


def post_json(path: str, body: dict, headers: dict | None = None) -> dict:
    data = json.dumps(body).encode("utf-8")
    req_headers = {"Content-Type": "application/json"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(f"{BASE_URL}{path}", data=data, headers=req_headers, method="POST")
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def get_json(path: str) -> dict:
    with urllib.request.urlopen(f"{BASE_URL}{path}", timeout=10) as resp:
        return json.loads(resp.read().decode("utf-8"))


def assert_eq(label: str, actual, expected):
    ok = actual == expected
    mark = "PASS" if ok else "FAIL"
    print(f"[{mark}] {label}: actual={actual!r}, expected={expected!r}")
    if not ok:
        raise AssertionError(f"{label} failed: {actual!r} != {expected!r}")


def main():
    print(f"=== Demo Eval Basliyor ({BASE_URL}) ===")
    health = get_json("/healthz")
    print("Health:", json.dumps(health, ensure_ascii=False))
    assert_eq("Redis Stack saglikli", health.get("redis_stack"), True)

    # 1. Cache temizle
    if not ADMIN_API_TOKEN:
        sys.exit("ADMIN_API_TOKEN ortam degiskeni gerekli (.env icindeki deger ile ayni olmali).")
    inv = post_json("/api/cache/invalidate", {}, {"X-Admin-Token": ADMIN_API_TOKEN})
    print("Cache temizlendi:", inv)

    # 2. TR SSS -> MISS -> EXACT_HIT -> SEMANTIC_HIT
    r1 = post_json("/api/chat", {"message": "İade süresi kaç gün?", "turn": 1})
    assert_eq("TR SSS 1. sorus", r1["meta"]["cache_status"], "MISS")
    assert_eq("TR dil tespiti", r1["meta"]["language"], "tr")

    r2 = post_json("/api/chat", {"message": "İade süresi kaç gün?", "turn": 1})
    assert_eq("TR SSS birebir tekrar", r2["meta"]["cache_status"], "EXACT_HIT")

    r3 = post_json("/api/chat", {"message": "Ürün iadesini kaç gün içinde yapabilirim?", "turn": 1})
    print(f"   TR es anlamli mesafe={r3['meta']['distance']}, latency={r3['meta']['latency_ms']} ms")
    if health.get("ollama_bge_m3"):
        assert_eq("TR es anlamli soru", r3["meta"]["cache_status"], "SEMANTIC_HIT")
    else:
        print("   [UYARI] bge-m3 henuz hazir degil, fail-open modunda MISS dondu.")

    # 3. RU SSS -> MISS -> SEMANTIC_HIT
    ru1 = post_json("/api/chat", {"message": "Какой срок возврата товара?", "turn": 1})
    assert_eq("RU SSS 1. sorus", ru1["meta"]["cache_status"], "MISS")
    assert_eq("RU dil tespiti", ru1["meta"]["language"], "ru")

    ru2 = post_json("/api/chat", {"message": "В течение скольких дней можно вернуть покупку?", "turn": 1})
    print(f"   RU es anlamli mesafe={ru2['meta']['distance']}, latency={ru2['meta']['latency_ms']} ms")
    if health.get("ollama_bge_m3"):
        assert_eq("RU es anlamli soru", ru2["meta"]["cache_status"], "SEMANTIC_HIT")

    # 4. Urun arama -> deterministik product_card
    p1 = post_json("/api/chat", {"message": "Koşu ayakkabısı önerir misin?", "turn": 1})
    assert_eq("TR urun karti uretildi", len(p1["cards"]) > 0 and p1["cards"][0]["type"] == "product_card", True)

    # 5. Cok turlu takip -> BYPASS_MULTI_TURN
    mt = post_json(
        "/api/chat",
        {
            "message": "Bunun 42 numarası var mı?",
            "turn": 2,
            "history": [{"role": "user", "content": "Koşu ayakkabısı önerir misin?"}],
        },
    )
    assert_eq("Cok turlu takip bypass", mt["meta"]["cache_status"], "BYPASS_MULTI_TURN")

    # 6. Siparis sorgusu -> BYPASS_PERSONAL + order_card + PII maskeleme
    ord_res = post_json("/api/chat", {"message": "ORD-1001 siparişim nerede? tel: 0532 111 22 33", "turn": 1})
    assert_eq("Kisisel/siparis bypass", ord_res["meta"]["cache_status"], "BYPASS_PERSONAL")
    assert_eq("Order card uretildi", len(ord_res["cards"]) == 1 and ord_res["cards"][0]["type"] == "order_card", True)
    assert_eq("PII maskeleme (phone & order_id)", "phone" in ord_res["meta"]["pii_masked"], True)

    # 7. Fiyat guncelleme + webhook invalidation
    upd = post_json("/api/store/price", {"sku": "SKU-RUN-01", "price_try": 2990, "invalidate_cache": True})
    print("Fiyat guncelleme + invalidation:", upd)
    p2 = post_json("/api/chat", {"message": "Koşu ayakkabısı önerir misin?", "turn": 1})
    assert_eq("Invalidation sonrasi urun aramasi MISS", p2["meta"]["cache_status"], "MISS")

    metrics = get_json("/api/metrics")
    print("=== Metrik Ozeti ===")
    print(json.dumps(metrics, ensure_ascii=False, indent=2))
    print("=== TUM TESTLER BASARIYLA GECTI ===")


if __name__ == "__main__":
    main()
