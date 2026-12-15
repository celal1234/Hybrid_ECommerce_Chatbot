import httpx
from .config import settings


async def get_embedding(text: str) -> list[float] | None:
    """
    Yerel Ollama üzerindeki bge-m3 modeliyle embedding üretir.
    Fail-Open: Timeout veya bağlantı hatasında None döner, sistem durmaz.
    """
    timeout = httpx.Timeout(settings.embedding_timeout_sec)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            resp = await client.post(
                f"{settings.ollama_base_url}/api/embed",
                json={"model": settings.embedding_model, "input": text},
            )
            if resp.status_code == 200:
                data = resp.json()
                embeddings = data.get("embeddings")
                if embeddings and isinstance(embeddings[0], list):
                    return embeddings[0]
        except Exception:
            pass

        # Eski Ollama sürümü uyumluluğu (/api/embeddings)
        try:
            resp = await client.post(
                f"{settings.ollama_base_url}/api/embeddings",
                json={"model": settings.embedding_model, "prompt": text},
            )
            if resp.status_code == 200:
                vec = resp.json().get("embedding")
                if isinstance(vec, list) and vec:
                    return vec
        except Exception:
            return None
    return None


async def check_ollama_ready() -> tuple[bool, list[str]]:
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(2.5)) as client:
            resp = await client.get(f"{settings.ollama_base_url}/api/tags")
            if resp.status_code == 200:
                models = [m.get("name", "") for m in resp.json().get("models", [])]
                has_bge = any(settings.embedding_model in name for name in models)
                return has_bge, models
    except Exception:
        pass
    return False, []
