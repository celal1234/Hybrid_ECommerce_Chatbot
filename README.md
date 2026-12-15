# Çok Dilli (TR/RU) Hibrit Self-Hosted E-Ticaret Chatbot — Demo Projesi

Bu proje, CPU-only bir sunucuda çalışan **izole Redis Stack (RediSearch) + yerel `bge-m3` embedding + düşük maliyetli bulut LLM (hibrit)** mimarisini uçtan uca göstermek için hazırlanmış örnek (showcase) uygulamadır.

## Mimari Özellikler

- **CPU-Only + Hibrit Bulut LLM:** Yerel sunucuda GPU gerekmeden `bge-m3` embedding ve semantik önbellek çalışır; yanıt üretimi `.env` ile seçilen **Gemini Flash-Lite**, **GPT-4o-mini** veya anahtarsız **Mock Demo** modunda çalışır.
- **İzole Redis Stack Semantik Cache:** RediSearch `FLAT` + `COSINE` vektör indeksi ve `language` (`tr`/`ru`) + `version` bölümlemesi.
- **İlk Tur Kuralı (Uygunluk Kapısı):**
  - 1. tur bağımsız SSS/ürün sorguları → `EXACT_HIT` / `SEMANTIC_HIT`
  - 2. tur ve sonrası takip mesajları → `BYPASS_MULTI_TURN`
  - Sipariş ve kişisel veri sorguları (`ORD-1001`, telefon, e-posta, TCKN) → `BYPASS_PERSONAL` + PII maskeleme
- **Deterministik JSON Kartlar:** Ürün ve sipariş kartları LLM'e serbest JSON yazdırılmadan doğrudan mağaza API'sinden üretilir.
- **Fail-Open & Webhook Invalidation:** Ollama/Redis erişilemezse sistem kesintiye uğramadan devam eder; fiyat/stok değişiminde `POST /api/cache/invalidate` ile önbellek anında temizlenir.

## Hızlı Başlangıç

1. **Servisleri başlatın:**
   ```powershell
   docker compose up -d --build
   ```

2. **Yerel `bge-m3` embedding modelini indirin (ilk seferde ~1.2 GB):**
   ```powershell
   .\scripts\init_ollama.ps1
   ```

3. **Demo arayüzünü açın:**
   - Web Arayüzü & Canlı Mühendislik Paneli: `http://localhost:8080`
   - Gateway Sağlık Kontrolü: `http://localhost:8080/healthz`

4. **Otomatik uçtan uca doğrulama testini çalıştırın:**
   ```powershell
   python .\scripts\eval_demo.py
   ```

## Canlı Bulut LLM Bağlama (Gemini veya OpenAI)

`.env` dosyasında ilgili satırları doldurup `gateway` servisini yeniden başlatmanız yeterlidir:

```env
# Gemini Flash-Lite için:
LLM_PROVIDER=gemini
GEMINI_API_KEY=AIza...

# veya GPT-4o-mini için:
LLM_PROVIDER=openai
OPENAI_API_KEY=sk-...
```

```powershell
docker compose up -d gateway
```

## Opsiyonel Dify Community Edition Entegrasyonu

Dify CE ile kullanmak için `docker-compose.dify.yml` dosyasını Dify'ın `docker/` klasörüne koyup güvenlik sıkılaştırmalarıyla (5003 port kilidi, Weaviate anonim erişim kapalı, iç ağ Ollama) başlatabilir, ardından `.env` içinde `ORCHESTRATOR=dify` ve `DIFY_API_KEY` ayarlayabilirsiniz.
