const messagesEl = document.getElementById("messages");
const chatForm = document.getElementById("chatForm");
const chatInput = document.getElementById("chatInput");
const sendBtn = document.getElementById("sendBtn");
const turnIndicator = document.getElementById("turnIndicator");
const resetChatBtn = document.getElementById("resetChatBtn");
const healthBadges = document.getElementById("healthBadges");
const shadowToggle = document.getElementById("shadowToggle");
const opsToast = document.getElementById("opsToast");

let turn = 1;
let history = [];
let demoPrice = 2890;

function updateTurnUI() {
  turnIndicator.textContent =
    turn === 1
      ? "Aktif Tur: 1 (İlk tur — önbelleğe uygun)"
      : `Aktif Tur: ${turn} (Çok turlu takip — semantik cache BYPASS)`;
}

function statusClass(status) {
  if (status === "EXACT_HIT" || status === "SEMANTIC_HIT") return "ok";
  if (status && status.startsWith("BYPASS")) return "warn";
  return "info";
}

function showToast(text) {
  opsToast.textContent = text;
  opsToast.hidden = false;
  setTimeout(() => { opsToast.hidden = true; }, 4500);
}

function renderCards(cards) {
  if (!cards || !cards.length) return null;
  const row = document.createElement("div");
  row.className = "cards-row";

  for (const c of cards) {
    const el = document.createElement("div");
    el.className = "json-card";

    if (c.type === "product_card") {
      el.innerHTML = `
        <div class="card-top">
          <span class="badge info">${c.sku}</span>
          <span class="badge ok">${c.badge || "Stokta"}</span>
        </div>
        <h4>${c.title}</h4>
        <p>${c.description}</p>
        <div class="card-top">
          <span class="price">${c.price_try.toLocaleString("tr-TR")} TL</span>
          <span>Stok: ${c.stock} • ★ ${c.rating}</span>
        </div>
        <p style="margin-top:4px;font-size:11px;">Bedenler: ${c.sizes.join(", ")}</p>
      `;
    } else if (c.type === "order_card") {
      const itemsHtml = (c.items || [])
        .map((it) => `<li>${it.name} × ${it.qty} (${it.price_try} TL)</li>`)
        .join("");
      el.innerHTML = `
        <div class="card-top">
          <span class="badge warn">${c.order_id}</span>
          <span class="badge ok">${c.status}</span>
        </div>
        <p><strong>Kargo:</strong> ${c.carrier} (${c.tracking_no})</p>
        <p><strong>Tahmini Teslim:</strong> ${c.eta}</p>
        <ul style="margin:4px 0;padding-left:16px;">${itemsHtml}</ul>
        <div class="price">Toplam: ${c.total_try.toLocaleString("tr-TR")} TL</div>
      `;
    }
    row.appendChild(el);
  }
  return row;
}

function appendMessage(role, text, meta = null, cards = []) {
  const wrap = document.createElement("div");
  wrap.className = `msg ${role}`;

  const bubble = document.createElement("div");
  bubble.className = "bubble";
  bubble.textContent = text;
  wrap.appendChild(bubble);

  const cardsEl = renderCards(cards);
  if (cardsEl) wrap.appendChild(cardsEl);

  if (meta) {
    const metaEl = document.createElement("div");
    metaEl.className = "msg-meta";
    const cls = statusClass(meta.cache_status);
    metaEl.innerHTML = `
      <span class="badge ${cls}">${meta.cache_status}</span>
      <span class="badge muted">${meta.language.toUpperCase()}</span>
      <span class="badge muted">${meta.latency_ms} ms</span>
      ${meta.distance !== null && meta.distance !== undefined ? `<span class="badge muted">dist: ${meta.distance}</span>` : ""}
      ${meta.fail_open ? `<span class="badge danger">FAIL-OPEN</span>` : ""}
    `;
    wrap.appendChild(metaEl);
  }

  messagesEl.appendChild(wrap);
  messagesEl.scrollTop = messagesEl.scrollHeight;
}

function updateLastMeta(meta) {
  document.getElementById("mStatus").textContent = meta.cache_status;
  document.getElementById("mLang").textContent = meta.language.toUpperCase();
  document.getElementById("mLatency").textContent = `${meta.latency_ms} ms`;
  document.getElementById("mDist").textContent =
    meta.distance !== null && meta.distance !== undefined ? String(meta.distance) : "—";
  document.getElementById("mProvider").textContent = meta.provider;
  document.getElementById("mPii").textContent =
    meta.pii_masked && meta.pii_masked.length ? meta.pii_masked.join(", ") : "Yok";

  const matchedEl = document.getElementById("mMatched");
  if (meta.shadow_note) {
    matchedEl.textContent = meta.shadow_note;
    matchedEl.hidden = false;
  } else if (meta.matched_question && (meta.cache_status === "SEMANTIC_HIT" || meta.cache_status === "EXACT_HIT")) {
    matchedEl.textContent = `Eşleşen önbellek sorusu: "${meta.matched_question}"`;
    matchedEl.hidden = false;
  } else {
    matchedEl.hidden = true;
  }
}

async function fetchHealth() {
  try {
    const res = await fetch("/healthz");
    const data = await res.json();
    healthBadges.innerHTML = `
      <span class="badge ${data.redis_stack ? "ok" : "danger"}">Redis Stack: ${data.redis_stack ? "Aktif" : "Kapalı"}</span>
      <span class="badge ${data.ollama_bge_m3 ? "ok" : "warn"}">bge-m3: ${data.ollama_bge_m3 ? "Hazır" : "İndiriliyor / Fail-Open"}</span>
      <span class="badge info">LLM: ${data.llm_provider}</span>
    `;
    shadowToggle.checked = Boolean(data.shadow_mode);
  } catch {
    healthBadges.innerHTML = `<span class="badge danger">Gateway erişilemiyor</span>`;
  }
}

async function fetchMetrics() {
  try {
    const res = await fetch("/api/metrics");
    const m = await res.json();
    document.getElementById("sHitRate").textContent = `${m.cache_hit_rate_pct}%`;
    document.getElementById("sTotal").textContent = m.total_requests;
    document.getElementById("sExact").textContent = m.exact_hits;
    document.getElementById("sSem").textContent = m.semantic_hits;
    document.getElementById("sMiss").textContent = m.misses;
    document.getElementById("sBypass").textContent = m.bypass_multi_turn + m.bypass_personal;
    document.getElementById("sLatencyAvg").textContent =
      `Ort. Hit: ${m.avg_hit_ms} ms | Ort. Miss: ${m.avg_miss_ms} ms | Redis Kayıt: ${m.redis_entries.exact} exact / ${m.redis_entries.semantic} semantik`;
  } catch {
    // sessiz geç
  }
}

async function sendMessage(text) {
  appendMessage("user", text);
  sendBtn.disabled = true;

  try {
    const res = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: text, turn, history }),
    });
    const data = await res.json();
    appendMessage("bot", data.answer, data.meta, data.cards);
    updateLastMeta(data.meta);

    history.push({ role: "user", content: text });
    history.push({ role: "assistant", content: data.answer });
    turn += 1;
    updateTurnUI();
    await fetchMetrics();
  } catch (err) {
    appendMessage("bot", `Bağlantı hatası: ${err.message}`);
  } finally {
    sendBtn.disabled = false;
    chatInput.focus();
  }
}

chatForm.addEventListener("submit", (e) => {
  e.preventDefault();
  const text = chatInput.value.trim();
  if (!text) return;
  chatInput.value = "";
  sendMessage(text);
});

resetChatBtn.addEventListener("click", () => {
  turn = 1;
  history = [];
  updateTurnUI();
  showToast("Sohbet turu 1'e sıfırlandı (ilk tur önbelleğe uygun).");
});

document.querySelectorAll(".chip").forEach((btn) => {
  btn.addEventListener("click", () => {
    if (btn.dataset.reset === "1") {
      turn = 1;
      history = [];
      updateTurnUI();
    } else if (turn === 1) {
      turn = 2;
      updateTurnUI();
    }
    sendMessage(btn.dataset.msg);
  });
});

// Yönetim uçları X-Admin-Token ister. Token sayfaya gömülmez: kullanıcıdan istenir
// ve yalnızca bu sekmenin sessionStorage'ında tutulur.
function getAdminToken() {
  let token = "";
  try { token = sessionStorage.getItem("adminToken") || ""; } catch (e) {}
  if (!token) {
    token = (window.prompt("Yönetici token'ı (ADMIN_API_TOKEN):") || "").trim();
    if (token) { try { sessionStorage.setItem("adminToken", token); } catch (e) {} }
  }
  return token;
}

async function adminPost(path, body) {
  const token = getAdminToken();
  if (!token) {
    showToast("Bu işlem için yönetici token'ı gerekli.");
    return null;
  }
  const res = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Admin-Token": token },
    body: JSON.stringify(body),
  });
  if (res.status === 401 || res.status === 403) {
    try { sessionStorage.removeItem("adminToken"); } catch (e) {}
    showToast("Yönetici token'ı geçersiz veya sunucuda tanımlı değil.");
    return null;
  }
  return res.json();
}

shadowToggle.addEventListener("change", async () => {
  const data = await adminPost("/api/config/runtime", { shadow_mode: shadowToggle.checked });
  if (!data) {
    shadowToggle.checked = !shadowToggle.checked;
    return;
  }
  showToast(`Gölge Modu (Shadow Mode): ${shadowToggle.checked ? "AÇIK" : "KAPALI"}`);
});

document.getElementById("priceWebhookBtn").addEventListener("click", async () => {
  const data = await adminPost("/api/store/price", { sku: "SKU-RUN-01", price_try: demoPrice + 100, invalidate_cache: true });
  if (!data) return;
  demoPrice += 100;
  showToast(`SKU-RUN-01 yeni fiyat: ${data.product.price_try} TL. Temizlenen önbellek anahtarı: ${data.invalidated_cache_keys}`);
  await fetchMetrics();
});

document.getElementById("clearCacheBtn").addEventListener("click", async () => {
  const data = await adminPost("/api/cache/invalidate", {});
  if (!data) return;
  showToast(`Önbellek temizlendi (${data.deleted_keys} anahtar silindi).`);
  await fetchMetrics();
});

document.getElementById("refreshMetricsBtn").addEventListener("click", () => {
  fetchHealth();
  fetchMetrics();
});

updateTurnUI();
fetchHealth();
fetchMetrics();
setInterval(fetchHealth, 15000);
