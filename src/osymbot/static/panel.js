"use strict";
const $ = (id) => document.getElementById(id);
const el = (tag, props = {}, ...kids) => { const n = Object.assign(document.createElement(tag), props); n.append(...kids); return n; };
const fmt = new Intl.DateTimeFormat("tr-TR", { day: "numeric", month: "long", hour: "2-digit", minute: "2-digit", timeZone: "Europe/Istanbul" });
const when = (iso) => iso ? fmt.format(new Date(iso)) : "Henüz yok";
const day = (d) => d ? d.split("-").reverse().join(".") : "Tarih yok";
const OUTCOME = {
  ok: ["Başarılı", "ok"], bootstrap: ["İlk kurulum", "ok"], network: ["Siteye ulaşılamadı", "warn"],
  blocked: ["Site isteği engelledi", "fail"], anomaly: ["Sayfa yapısı değişmiş olabilir", "fail"], telegram: ["Telegram'a gönderilemedi", "fail"],
};
const STATUS = { sent: "Gönderildi", pending: "Gönderim bekliyor", skipped: "Atlandı", baseline: "Kurulumda vardı" };
let S = null, limit = 50, prefsDirty = false, toastTimer;

function toast(text, bad = false) {
  const t = $("toast"); t.textContent = text; t.className = bad ? "show bad" : "show";
  clearTimeout(toastTimer); toastTimer = setTimeout(() => { t.className = ""; }, bad ? 7000 : 3500);
}
async function post(path, body = {}) {
  let res;
  try { res = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json", "X-Osymbot": "1" }, body: JSON.stringify(body) }); }
  catch { throw new Error("Panele ulaşılamıyor."); }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || "İstek başarısız.");
  return data;
}
async function act(button, fn) {
  if (button) button.disabled = true;
  try { const r = await fn(); if (r && r.message) toast(r.message); return r; }
  catch (e) { toast(e.message, true); }
  finally { if (button) button.disabled = false; await refresh(); }
}
async function refresh() {
  try {
    const res = await fetch("/api/state"); const data = await res.json();
    if (!res.ok) throw new Error(data.error);
    S = data; $("offline").hidden = true; render();
  } catch (e) { $("offline").textContent = e.message && !/fetch/i.test(e.message) ? e.message : "Panele ulaşılamıyor. Konteyner çalışıyor mu?"; $("offline").hidden = false; }
}

function render() {
  const { status: st, telegram: tg, announcements: a } = S;
  const last = st.history[0];
  $("headline").textContent = st.running ? "Kontrol ediliyor…" : !tg.ready ? "Kurulum bekliyor"
    : !st.bootstrapped ? "İlk kontrol bekliyor" : last && OUTCOME[last.outcome]?.[1] !== "ok" ? "Son kontrolde sorun oldu" : "Çalışıyor";
  $("subline").textContent = st.failures ? `Art arda ${st.failures} başarısız kontrol.` : "";
  $("run").disabled = st.running || !tg.ready || !st.bootstrapped;
  const ns = $("next-step"); ns.hidden = tg.ready && st.bootstrapped;
  ns.replaceChildren(tg.ready ? "Telegram hazır. " : "Bildirim alabilmek için ", el("a", { href: "#telegram", textContent: tg.ready ? "İlk kontrolü başlat" : "Telegram botunu bağla" }), ".");
  $("run-error").hidden = !st.error; $("run-error").textContent = st.error || "";
  $("f-last").textContent = when(st.last_success);
  $("f-next").textContent = tg.ready ? when(st.next_run) : "Kurulumdan sonra";
  $("f-count").textContent = a.length; $("f-sent").textContent = a.filter((x) => x.status === "sent").length;
  $("history").replaceChildren(...(st.history.length ? st.history.map((h) => {
    const [label, cls] = OUTCOME[h.outcome] || [h.outcome, ""];
    return el("tr", {}, el("td", { textContent: when(h.utc) }), el("td", { textContent: label, className: cls, title: h.detail || "" }),
      el("td", { textContent: h.new }), el("td", { textContent: h.sent }), el("td", { textContent: h.skipped }), el("td", { textContent: h.reminders ?? "–" }));
  }) : [el("tr", {}, el("td", { colSpan: 6, textContent: "Henüz kontrol yapılmadı." }))]));
  renderList(); renderCalendar(); renderTelegram(); renderExams(); if (!prefsDirty) renderPrefs();
}
function renderList() {
  const q = $("q").value.trim().toLocaleLowerCase("tr"), s = $("q-status").value;
  const rows = S.announcements.filter((x) => (!s || x.status === s) && (!q || `${x.title} ${x.exam || ""}`.toLocaleLowerCase("tr").includes(q)));
  $("q-count").textContent = `${rows.length} duyuru`;
  $("list").replaceChildren(...(rows.length ? rows.slice(0, limit).map((x) => {
    const safe = x.url.startsWith("https://osym.gov.tr/") || x.url.startsWith("https://www.osym.gov.tr/");
    const title = safe ? el("a", { href: x.url, target: "_blank", rel: "noopener noreferrer", textContent: x.title }) : el("span", { textContent: x.title });
    return el("li", {}, title, el("div", { className: "meta" }, el("span", { textContent: day(x.published) }), el("span", { textContent: x.exam || "❓ Tanınmayan sınav" }),
      el("span", { textContent: `${x.emoji} ${x.event}` }), el("span", { className: x.status, textContent: STATUS[x.status] + (x.reason ? `: ${x.reason}` : "") })));
  }) : [el("li", { className: "muted", textContent: S.announcements.length ? "Aramana uyan duyuru yok." : "İlk kontrolden sonra duyurular burada görünür." })]));
  $("more").hidden = rows.length <= limit;
}
function chatRows(chats) {
  const chosen = new Map(S.telegram.chats.map((c) => [c.id, c.name]));
  for (const c of chats) if (!chosen.has(c.id)) chosen.set(c.id, c.name);
  const active = new Set(S.telegram.chats.map((c) => c.id));
  $("chats").replaceChildren(...[...chosen].map(([id, name]) => {
    const box = el("input", { type: "checkbox", checked: active.has(id) });
    box.addEventListener("change", () => act(box, () => {
      const list = S.telegram.chats.filter((c) => c.id !== id);
      if (box.checked) list.push({ id, name });
      return post("/api/telegram/chats", { chats: list });
    }));
    return el("label", { className: "check" }, box, `${name || "Sohbet"} (${id})`);
  }));
}
function renderCalendar() {
  const c = S.calendar, rows = c.rows.filter((r) => r.on || $("cal-all").checked);
  $("cal-state").textContent = !S.preferences.reminders ? "Hatırlatmalar kapalı. Ayarlar bölümünden açabilirsin."
    : c.updated ? `Son okuma: ${when(c.updated)}.${c.failures ? ` Takvim ${c.failures} gündür okunamıyor; son okunan tarihler kullanılıyor.` : ""}`
      : "Takvim bir sonraki kontrolde okunacak.";
  $("cal").replaceChildren(...(rows.length ? rows.map((r) => el("tr", { className: r.on ? "" : "muted" },
    el("td", { textContent: r.name }), el("td", { textContent: (r.pre ? `Ön başvuru: ${r.pre}; ` : "") + r.apply }),
    el("td", { textContent: r.late || "–" }), el("td", { textContent: r.exam_date || "–" })))
    : [el("tr", {}, el("td", { colSpan: 4, textContent: "Gösterilecek başvuru yok." }))]));
}
let found = [];
function renderTelegram() {
  const t = S.telegram;
  $("bot-state").textContent = t.has_token ? `Bağlı: ${t.bot_username ? "@" + t.bot_username : "token kayıtlı"}. Token güvenlik için gösterilmez; değiştirmek için yenisini yapıştır.` : "Henüz bağlı değil.";
  $("remove").hidden = !t.has_token; $("discover").disabled = !t.has_token; $("test").disabled = !t.ready;
  if (t.bot_username) $("chat-help").replaceChildren("Telegram'da ", el("a", { href: `https://t.me/${encodeURIComponent(t.bot_username)}`, target: "_blank", rel: "noopener noreferrer", textContent: "@" + t.bot_username }), " botuna ", el("code", { textContent: "/start" }), " yaz, sonra sohbetleri bul.");
  if (!$("chats").contains(document.activeElement)) chatRows(t.has_token ? found : []);
  $("first-run").hidden = S.status.bootstrapped; $("bootstrap").disabled = !t.ready || S.status.running;
}
function renderExams() {
  for (const aud of ["open", "niche"]) {
    const box = $("exams-" + aud); if (box.contains(document.activeElement)) continue;
    box.replaceChildren(...S.exams.filter((e) => e.audience === aud).map((e) => {
      const n = e.override ?? e.file_notify;
      const on = n === "default" ? (aud === "open" || S.preferences.niche_policy === "send") : n === "true";
      const input = el("input", { type: "checkbox", checked: on });
      input.addEventListener("change", () => { input.blur(); act(null, () => post("/api/exam", { id: e.id, notify: input.checked ? "true" : "false" })); });
      return el("li", {}, el("label", { className: "check" }, input, e.name));
    }));
  }
}
function renderPrefs() {
  const f = $("prefs");
  for (const [k, v] of Object.entries(S.preferences)) { const i = f.elements[k]; if (i) { if (i.type === "checkbox") i.checked = v; else i.value = v; } }
}
function route() {
  const id = location.hash.slice(1), name = $("p-" + id) ? id : "durum";
  for (const s of document.querySelectorAll("main > section")) s.hidden = s.id !== "p-" + name;
  for (const a of document.querySelectorAll("nav a")) { if (a.hash === "#" + name) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current"); }
}

addEventListener("hashchange", () => { route(); scrollTo(0, 0); });
$("run").addEventListener("click", (e) => act(e.currentTarget, () => post("/api/run")));
$("q").addEventListener("input", () => { limit = 50; if (S) renderList(); });
$("q-status").addEventListener("change", () => { limit = 50; if (S) renderList(); });
$("cal-all").addEventListener("change", () => { if (S) renderCalendar(); });
$("more").addEventListener("click", () => { limit += 100; renderList(); });
$("token-form").addEventListener("submit", (e) => { e.preventDefault(); act(e.submitter, async () => { const r = await post("/api/telegram/token", { token: $("token").value }); $("token").value = ""; found = []; return r; }); });
$("remove").addEventListener("click", (e) => { if (confirm("Telegram bağlantısı kaldırılsın mı? Bildirimler durur.")) act(e.currentTarget, async () => { const r = await post("/api/telegram/remove"); found = []; return r; }); });
$("discover").addEventListener("click", (e) => act(e.currentTarget, async () => { found = (await post("/api/telegram/discover")).chats; return { message: found.length ? `${found.length} sohbet bulundu. Seninkini işaretle.` : "Sohbet bulunamadı. Bota /start yazıp tekrar dene." }; }));
$("test").addEventListener("click", (e) => act(e.currentTarget, () => post("/api/telegram/test")));
$("bootstrap").addEventListener("click", (e) => act(e.currentTarget, async () => { await post("/api/preferences", { bootstrap_digest_days: Number($("digest-days").value) }); const r = await post("/api/run"); location.hash = "durum"; return r; }));
$("prefs").addEventListener("input", () => { prefsDirty = true; });
$("prefs").addEventListener("submit", (e) => { e.preventDefault(); const f = e.target.elements; act(e.submitter, async () => {
  const r = await post("/api/preferences", { run_time: f.run_time.value, min_priority: f.min_priority.value, unknown_policy: f.unknown_policy.value, niche_policy: f.niche_policy.value, digest_threshold: Number(f.digest_threshold.value), enrich: f.enrich.checked, reminders: f.reminders.checked });
  prefsDirty = false; return r; }); });
route(); refresh();
(function poll() { setTimeout(async () => { if (!document.hidden) await refresh(); poll(); }, S && S.status.running ? 2000 : 10000); })();
