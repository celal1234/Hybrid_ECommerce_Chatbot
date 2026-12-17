import secrets
import time
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from .cache import cache_store
from .config import settings
from .embeddings import check_ollama_ready, get_embedding
from .gate import evaluate_eligibility
from .language import detect_language
from .llm import verify_semantic_match
from .pii import scan_and_mask_pii
from .rag import run_orchestrator
from .store import store

app = FastAPI(title="E-Ticaret Çok Dilli (TR/RU) Hibrit Chatbot Gateway", version="2.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Bellek içi demo metrikleri
METRICS: dict[str, Any] = {
    "total_requests": 0,
    "exact_hits": 0,
    "semantic_hits": 0,
    "shadow_candidates": 0,
    "misses": 0,
    "bypass_multi_turn": 0,
    "bypass_personal": 0,
    "fail_open_events": 0,
    "latencies_hit_ms": [],
    "latencies_miss_ms": [],
}

RUNTIME_FLAGS = {
    "shadow_mode": settings.shadow_mode,
    "enable_llm_cache_verifier": settings.enable_llm_cache_verifier,
    "distance_threshold": settings.semantic_distance_threshold,
}



def _token_ok(provided: str | None, expected: str) -> bool:
    if not expected or provided is None:
        return False
    return secrets.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))


async def require_admin(x_admin_token: str | None = Header(default=None)) -> None:
    """Yonetim uclarini korur: X-Admin-Token basligi ADMIN_API_TOKEN ile eslesmeli."""
    if not settings.admin_api_token:
        raise HTTPException(status_code=403, detail="Yönetici API'si kapalı (ADMIN_API_TOKEN ayarlanmamış)")
    if not _token_ok(x_admin_token, settings.admin_api_token):
        raise HTTPException(status_code=401, detail="Geçersiz yönetici token")


class HistoryItem(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=1500)
    turn: int = Field(default=1, ge=1)
    history: list[HistoryItem] = Field(default_factory=list)


class InvalidateRequest(BaseModel):
    category: str | None = None  # faq | product | None (tümü)
    language: str | None = None  # tr | ru | None (tümü)


class PriceUpdateRequest(BaseModel):
    sku: str
    price_try: int = Field(..., ge=1)
    invalidate_cache: bool = True


class RuntimeConfigRequest(BaseModel):
    shadow_mode: bool | None = None
    distance_threshold: float | None = Field(default=None, ge=0.01, le=0.6)


class CacheLookupRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=1500)
    turn: int = Field(default=1, ge=1)


class CacheStoreRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=1500)
    answer: str = Field(..., min_length=1, max_length=6000)
    category: str = Field(default="faq")  # faq | product
    language: str | None = None


@app.get("/healthz")
async def healthz() -> dict[str, Any]:
    redis_ok = cache_store.is_healthy()
    bge_ok, models = await check_ollama_ready()
    return {
        "status": "ok",
        "redis_stack": redis_ok,
        "ollama_bge_m3": bge_ok,
        "ollama_models": models,
        "llm_provider": settings.llm_provider,
        "orchestrator": settings.orchestrator,
        "shadow_mode": RUNTIME_FLAGS["shadow_mode"],
    }


@app.post("/api/chat")
async def chat(req: ChatRequest, response: Response) -> dict[str, Any]:
    t0 = time.perf_counter()
    METRICS["total_requests"] += 1

    # 1. Mesaj bazlı TR/RU dil tespiti
    lang = detect_language(req.message)

    # 2. KVKK/GDPR PII tarama ve maskeleme
    pii = scan_and_mask_pii(req.message)

    # 3. Uygunluk Kapısı (ilk tur kuralı + kişisel veri bypass)
    gate = evaluate_eligibility(
        text=req.message,
        turn=req.turn,
        has_pii=bool(pii.found_types),
        order_id=pii.order_id,
    )

    cache_status = "MISS"
    matched_distance: float | None = None
    matched_question: str | None = None
    shadow_note: str | None = None
    fail_open = False
    embedding: list[float] | None = None

    if not gate.cacheable:
        cache_status = gate.bypass_reason or "BYPASS"
        if cache_status == "BYPASS_MULTI_TURN":
            METRICS["bypass_multi_turn"] += 1
        else:
            METRICS["bypass_personal"] += 1
    else:
        # 4. Tam eşleşme (Exact-Match)
        exact_payload = cache_store.get_exact(req.message, lang)
        if exact_payload:
            if RUNTIME_FLAGS["shadow_mode"]:
                METRICS["shadow_candidates"] += 1
                shadow_note = "SHADOW_EXACT_HIT (canlı yanıt dönüldü)"
            else:
                METRICS["exact_hits"] += 1
                latency_ms = round((time.perf_counter() - t0) * 1000, 1)
                METRICS["latencies_hit_ms"].append(latency_ms)
                response.headers["X-Cache-Status"] = "EXACT_HIT"
                return {
                    "answer": exact_payload["answer"],
                    "cards": exact_payload.get("cards", []),
                    "meta": {
                        "cache_status": "EXACT_HIT",
                        "language": lang,
                        "intent": exact_payload.get("intent", "faq"),
                        "provider": "redis:exact-match",
                        "distance": 0.0,
                        "matched_question": req.message,
                        "pii_masked": pii.found_types,
                        "latency_ms": latency_ms,
                        "turn": req.turn,
                        "fail_open": False,
                        "shadow_note": None,
                    },
                }

        # 5. Yerel bge-m3 Embedding + Semantik Cache (Fail-Open)
        embedding = await get_embedding(req.message)
        if embedding is None:
            fail_open = True
            METRICS["fail_open_events"] += 1
        else:
            sem_hit = cache_store.search_semantic(embedding, lang)
            if sem_hit is not None:
                matched_distance = round(sem_hit.distance, 4)
                matched_question = sem_hit.question
                threshold = RUNTIME_FLAGS["distance_threshold"]
                is_accepted = sem_hit.distance <= threshold

                if (
                    not is_accepted
                    and RUNTIME_FLAGS["enable_llm_cache_verifier"]
                    and sem_hit.distance <= settings.semantic_verify_loose_threshold
                ):
                    is_accepted = await verify_semantic_match(req.message, sem_hit.question)

                if is_accepted:
                    if RUNTIME_FLAGS["shadow_mode"]:
                        METRICS["shadow_candidates"] += 1
                        shadow_note = f"SHADOW_SEMANTIC_HIT (dist={matched_distance}, aday='{sem_hit.question}')"
                    else:
                        METRICS["semantic_hits"] += 1
                        latency_ms = round((time.perf_counter() - t0) * 1000, 1)
                        METRICS["latencies_hit_ms"].append(latency_ms)
                        response.headers["X-Cache-Status"] = "SEMANTIC_HIT"
                        return {
                            "answer": sem_hit.payload["answer"],
                            "cards": sem_hit.payload.get("cards", []),
                            "meta": {
                                "cache_status": "SEMANTIC_HIT",
                                "language": lang,
                                "intent": sem_hit.payload.get("intent", "faq"),
                                "provider": "redis-stack:bge-m3",
                                "distance": matched_distance,
                                "matched_question": matched_question,
                                "pii_masked": pii.found_types,
                                "latency_ms": latency_ms,
                                "turn": req.turn,
                                "fail_open": False,
                                "shadow_note": None,
                            },
                        }

    # 6. Cache Miss veya Bypass -> Orkestrasyon (RAG / Store / Bulut LLM)
    if gate.cacheable:
        METRICS["misses"] += 1

    history_dicts = [{"role": h.role, "content": h.content} for h in req.history]
    result = await run_orchestrator(
        masked_message=pii.masked_text,
        raw_message=req.message,
        lang=lang,
        order_id=pii.order_id,
        history=history_dicts,
    )

    # 7. İlk tur ve uygun ise Redis Stack'e kaydet
    if gate.cacheable and result.cache_category != "personal":
        ttl = settings.ttl_faq_sec
        if gate.category_hint == "live_product":
            ttl = settings.ttl_live_sec
        elif result.cache_category == "product":
            ttl = settings.ttl_product_sec

        payload_to_cache = {
            "answer": result.answer,
            "cards": result.cards,
            "intent": result.intent,
        }
        cache_store.set_exact(req.message, lang, payload_to_cache, ttl)
        if embedding is not None:
            cache_store.store_semantic(
                question=req.message,
                lang=lang,
                category=result.cache_category,
                embedding=embedding,
                payload=payload_to_cache,
                ttl_sec=ttl,
            )

    latency_ms = round((time.perf_counter() - t0) * 1000, 1)
    METRICS["latencies_miss_ms"].append(latency_ms)
    response.headers["X-Cache-Status"] = cache_status

    return {
        "answer": result.answer,
        "cards": result.cards,
        "meta": {
            "cache_status": cache_status,
            "language": lang,
            "intent": result.intent,
            "provider": result.provider,
            "distance": matched_distance,
            "matched_question": matched_question,
            "pii_masked": pii.found_types,
            "latency_ms": latency_ms,
            "turn": req.turn,
            "fail_open": fail_open,
            "shadow_note": shadow_note,
        },
    }


@app.post("/api/cache/lookup")
async def cache_lookup(req: CacheLookupRequest) -> dict[str, Any]:
    """
    Dify Chatflow HTTP Request dugumu icin salt-okunur Semantik Cache arama uc noktasi.
    Hit donerse Dify LLM'i hic cagirmadan hazir cevabi dogrudan kullaniciya doner.
    """
    lang = detect_language(req.query)
    pii = scan_and_mask_pii(req.query)
    gate = evaluate_eligibility(
        text=req.query,
        turn=req.turn,
        has_pii=bool(pii.found_types),
        order_id=pii.order_id,
    )
    if not gate.cacheable:
        return {
            "hit": False,
            "cache_status": gate.bypass_reason or "BYPASS",
            "language": lang,
            "answer": "",
            "distance": None,
            "matched_question": None,
        }

    exact = cache_store.get_exact(req.query, lang)
    if exact:
        return {
            "hit": True,
            "cache_status": "EXACT_HIT",
            "language": lang,
            "answer": exact.get("answer", ""),
            "distance": 0.0,
            "matched_question": req.query,
        }

    embedding = await get_embedding(req.query)
    if embedding is None:
        return {
            "hit": False,
            "cache_status": "FAIL_OPEN",
            "language": lang,
            "answer": "",
            "distance": None,
            "matched_question": None,
        }

    sem = cache_store.search_semantic(embedding, lang)
    if sem and sem.distance <= RUNTIME_FLAGS["distance_threshold"]:
        return {
            "hit": True,
            "cache_status": "SEMANTIC_HIT",
            "language": lang,
            "answer": sem.payload.get("answer", ""),
            "distance": round(sem.distance, 4),
            "matched_question": sem.question,
        }

    return {
        "hit": False,
        "cache_status": "MISS",
        "language": lang,
        "answer": "",
        "distance": round(sem.distance, 4) if sem else None,
        "matched_question": sem.question if sem else None,
    }


@app.post("/api/cache/store", dependencies=[Depends(require_admin)])
async def cache_store_entry(req: CacheStoreRequest) -> dict[str, Any]:
    """
    Dify Chatflow LLM cevabini urettikten sonra gelecek benzer sorular icin
    Exact + bge-m3 Semantik Cache'e kaydeder.
    """
    lang = req.language or detect_language(req.query)
    ttl = settings.ttl_product_sec if req.category == "product" else settings.ttl_faq_sec
    payload = {"answer": req.answer, "cards": [], "intent": req.category}

    cache_store.set_exact(req.query, lang, payload, ttl)
    embedding = await get_embedding(req.query)
    stored_semantic = False
    if embedding is not None:
        cache_store.store_semantic(
            question=req.query,
            lang=lang,
            category=req.category,
            embedding=embedding,
            payload=payload,
            ttl_sec=ttl,
        )
        stored_semantic = True

    return {
        "status": "stored",
        "language": lang,
        "category": req.category,
        "stored_exact": True,
        "stored_semantic": stored_semantic,
        "ttl_sec": ttl,
    }


@app.get("/api/store/orders/{order_id}")
async def get_order(order_id: str, lang: str = "tr") -> dict[str, Any]:
    card = store.get_order_card(order_id, lang)
    if not card:
        return {"found": False, "order_id": order_id}
    return {"found": True, "order": card}


@app.post("/api/cache/invalidate")
async def invalidate_cache(
    req: InvalidateRequest,
    x_admin_token: str | None = Header(default=None),
    x_webhook_token: str | None = Header(default=None),
) -> dict[str, Any]:
    # Yonetici token'i VEYA ayri webhook token'i kabul edilir; ikisi de yoksa reddedilir.
    if not (
        _token_ok(x_admin_token, settings.admin_api_token)
        or _token_ok(x_webhook_token, settings.invalidate_webhook_token)
    ):
        raise HTTPException(status_code=401, detail="Geçersiz veya eksik token")
    deleted = cache_store.invalidate(category=req.category, lang=req.language)
    return {
        "status": "invalidated",
        "deleted_keys": deleted,
        "category": req.category or "all",
        "language": req.language or "all",
    }


@app.get("/api/store/products")
async def get_products() -> dict[str, Any]:
    return {"products": store.list_products()}


@app.post("/api/store/price", dependencies=[Depends(require_admin)])
async def update_product_price(req: PriceUpdateRequest) -> dict[str, Any]:
    updated = store.update_price(req.sku, req.price_try)
    if not updated:
        raise HTTPException(status_code=404, detail="Ürün bulunamadı")
    deleted = 0
    if req.invalidate_cache:
        deleted = cache_store.invalidate(category="product")
    return {
        "status": "updated",
        "product": updated,
        "invalidated_cache_keys": deleted,
    }


@app.post("/api/config/runtime", dependencies=[Depends(require_admin)])
async def update_runtime_config(req: RuntimeConfigRequest) -> dict[str, Any]:
    if req.shadow_mode is not None:
        RUNTIME_FLAGS["shadow_mode"] = req.shadow_mode
    if req.distance_threshold is not None:
        RUNTIME_FLAGS["distance_threshold"] = req.distance_threshold
    return {"runtime": RUNTIME_FLAGS}


@app.get("/api/metrics")
async def get_metrics() -> dict[str, Any]:
    total = METRICS["total_requests"]
    hits = METRICS["exact_hits"] + METRICS["semantic_hits"]
    eligible = hits + METRICS["misses"]
    hit_rate = round((hits / eligible) * 100, 1) if eligible > 0 else 0.0
    avg_hit = (
        round(sum(METRICS["latencies_hit_ms"]) / len(METRICS["latencies_hit_ms"]), 1)
        if METRICS["latencies_hit_ms"]
        else 0.0
    )
    avg_miss = (
        round(sum(METRICS["latencies_miss_ms"]) / len(METRICS["latencies_miss_ms"]), 1)
        if METRICS["latencies_miss_ms"]
        else 0.0
    )
    return {
        "total_requests": total,
        "exact_hits": METRICS["exact_hits"],
        "semantic_hits": METRICS["semantic_hits"],
        "misses": METRICS["misses"],
        "bypass_multi_turn": METRICS["bypass_multi_turn"],
        "bypass_personal": METRICS["bypass_personal"],
        "shadow_candidates": METRICS["shadow_candidates"],
        "fail_open_events": METRICS["fail_open_events"],
        "cache_hit_rate_pct": hit_rate,
        "avg_hit_ms": avg_hit,
        "avg_miss_ms": avg_miss,
        "redis_entries": cache_store.count_entries(),
        "runtime": RUNTIME_FLAGS,
    }
