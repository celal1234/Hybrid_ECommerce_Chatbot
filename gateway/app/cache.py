import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any

import numpy as np
import redis

from .config import settings

INDEX_NAME = "idx:semantic_cache"
SEM_PREFIX = "semcache:"
EXACT_PREFIX = "exactcache:"


def normalize_text(text: str) -> str:
    cleaned = re.sub(r"\s+", " ", text.strip().lower())
    cleaned = re.sub(r"[?!.,;:]+$", "", cleaned)
    return cleaned


@dataclass
class SemanticHit:
    question: str
    payload: dict[str, Any]
    distance: float
    category: str


class SemanticCacheStore:
    """
    İzole Redis Stack (RediSearch) üzerinde Exact-Match ve bge-m3 Semantik Cache.
    Tüm hatalarda Fail-Open davranır (uygulamayı kesintiye uğratmaz).
    """

    def __init__(self) -> None:
        self._client: redis.Redis | None = None
        self._index_ready = False

    def _connect(self) -> redis.Redis | None:
        if self._client is not None:
            return self._client
        try:
            client = redis.Redis(
                host=settings.semantic_redis_host,
                port=settings.semantic_redis_port,
                password=settings.semantic_redis_password,
                socket_connect_timeout=1.0,
                socket_timeout=1.5,
                decode_responses=False,
            )
            client.ping()
            self._client = client
            return client
        except Exception:
            return None

    def ensure_index(self) -> bool:
        if self._index_ready:
            return True
        client = self._connect()
        if client is None:
            return False
        try:
            client.execute_command("FT.INFO", INDEX_NAME)
            self._index_ready = True
            return True
        except Exception:
            pass

        try:
            client.execute_command(
                "FT.CREATE",
                INDEX_NAME,
                "ON",
                "HASH",
                "PREFIX",
                "1",
                SEM_PREFIX,
                "SCHEMA",
                "language",
                "TAG",
                "category",
                "TAG",
                "version",
                "TAG",
                "question",
                "TEXT",
                "payload",
                "TEXT",
                "embedding",
                "VECTOR",
                "FLAT",
                "6",
                "TYPE",
                "FLOAT32",
                "DIM",
                str(settings.embedding_dim),
                "DISTANCE_METRIC",
                "COSINE",
            )
            self._index_ready = True
            return True
        except Exception:
            return False

    def is_healthy(self) -> bool:
        client = self._connect()
        if client is None:
            return False
        try:
            return bool(client.ping())
        except Exception:
            self._client = None
            self._index_ready = False
            return False

    def _exact_key(self, text: str, lang: str) -> str:
        norm = normalize_text(text)
        digest = hashlib.sha256(f"{settings.cache_version}:{lang}:{norm}".encode("utf-8")).hexdigest()[:24]
        return f"{EXACT_PREFIX}{lang}:{digest}"

    def get_exact(self, text: str, lang: str) -> dict[str, Any] | None:
        client = self._connect()
        if client is None:
            return None
        try:
            raw = client.get(self._exact_key(text, lang))
            if not raw:
                return None
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return None

    def set_exact(self, text: str, lang: str, payload: dict[str, Any], ttl_sec: int) -> None:
        client = self._connect()
        if client is None:
            return
        try:
            client.setex(
                self._exact_key(text, lang),
                ttl_sec,
                json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            )
        except Exception:
            return

    def search_semantic(self, embedding: list[float], lang: str) -> SemanticHit | None:
        if not self.ensure_index():
            return None
        client = self._connect()
        if client is None:
            return None
        try:
            vec_bytes = np.array(embedding, dtype=np.float32).tobytes()
            query = f"(@language:{{{lang}}} @version:{{{settings.cache_version}}})=>[KNN 1 @embedding $vec AS dist]"
            res = client.execute_command(
                "FT.SEARCH",
                INDEX_NAME,
                query,
                "PARAMS",
                "2",
                "vec",
                vec_bytes,
                "SORTBY",
                "dist",
                "RETURN",
                "4",
                "question",
                "payload",
                "dist",
                "category",
                "DIALECT",
                "2",
            )
            # res format: [total_count, key1, [field1, val1, ...]]
            if not res or len(res) < 3 or res[0] == 0:
                return None
            fields_list = res[2]
            parsed: dict[str, str] = {}
            for i in range(0, len(fields_list), 2):
                k = fields_list[i].decode("utf-8") if isinstance(fields_list[i], bytes) else str(fields_list[i])
                v = fields_list[i + 1].decode("utf-8") if isinstance(fields_list[i + 1], bytes) else str(fields_list[i + 1])
                parsed[k] = v

            distance = float(parsed.get("dist", "1.0"))
            payload = json.loads(parsed.get("payload", "{}"))
            return SemanticHit(
                question=parsed.get("question", ""),
                payload=payload,
                distance=distance,
                category=parsed.get("category", "general"),
            )
        except Exception:
            return None

    def store_semantic(
        self,
        question: str,
        lang: str,
        category: str,
        embedding: list[float],
        payload: dict[str, Any],
        ttl_sec: int,
    ) -> None:
        if not self.ensure_index():
            return
        client = self._connect()
        if client is None:
            return
        try:
            digest = hashlib.sha256(f"{settings.cache_version}:{lang}:{normalize_text(question)}".encode("utf-8")).hexdigest()[:24]
            key = f"{SEM_PREFIX}{category}:{lang}:{digest}"
            vec_bytes = np.array(embedding, dtype=np.float32).tobytes()
            client.hset(
                key,
                mapping={
                    "language": lang,
                    "category": category,
                    "version": settings.cache_version,
                    "question": question,
                    "payload": json.dumps(payload, ensure_ascii=False),
                    "embedding": vec_bytes,
                },
            )
            client.expire(key, ttl_sec)
        except Exception:
            return

    def invalidate(self, category: str | None = None, lang: str | None = None) -> int:
        client = self._connect()
        if client is None:
            return 0
        deleted = 0
        try:
            patterns: list[str] = []
            if category and lang:
                patterns.append(f"{SEM_PREFIX}{category}:{lang}:*")
                patterns.append(f"{EXACT_PREFIX}{lang}:*")
            elif category:
                patterns.append(f"{SEM_PREFIX}{category}:*")
                patterns.append(f"{EXACT_PREFIX}*")
            elif lang:
                patterns.append(f"{SEM_PREFIX}*:{lang}:*")
                patterns.append(f"{EXACT_PREFIX}{lang}:*")
            else:
                patterns.append(f"{SEM_PREFIX}*")
                patterns.append(f"{EXACT_PREFIX}*")

            for pattern in patterns:
                keys = list(client.scan_iter(match=pattern, count=200))
                if keys:
                    deleted += int(client.delete(*keys))
        except Exception:
            return deleted
        return deleted

    def count_entries(self) -> dict[str, int]:
        client = self._connect()
        if client is None:
            return {"exact": 0, "semantic": 0}
        try:
            exact_count = sum(1 for _ in client.scan_iter(match=f"{EXACT_PREFIX}*", count=200))
            sem_count = sum(1 for _ in client.scan_iter(match=f"{SEM_PREFIX}*", count=200))
            return {"exact": exact_count, "semantic": sem_count}
        except Exception:
            return {"exact": 0, "semantic": 0}


cache_store = SemanticCacheStore()
