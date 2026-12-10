/* Café POS — cashier web app. Sections: Caisse / Cuisine / Bar / Serveur /
   Stock / Rapports / Réglages (Serveur = shifts des serveurs en service).
   The cashier code is asked ONCE (first entry), then Stock / Rapports /
   Réglages open freely for the rest of the page load. */
"use strict";
initTheme($("#theme-btn"));

let token = sessionStorage.getItem("cashier-token") || null;
/* Unlock flag only (never the raw code): set on first successful code
   verification, kept in sessionStorage for this browser session, and
   cleared on page reload so the code is asked again after a reload. */
if (performance.getEntriesByType("navigation")[0]?.type === "reload")
  sessionStorage.removeItem("cashier-unlocked");
let cashierUnlocked = !!token &&
  sessionStorage.getItem("cashier-unlocked") === "1";
function setCashierUnlocked(value) {
  cashierUnlocked = value;
  if (value) sessionStorage.setItem("cashier-unlocked", "1");
  else sessionStorage.removeItem("cashier-unlocked");
}
let ws = null;
let currentView = "caisse";
const PROTECTED = ["stock", "rapports", "reglages"];
const call = (path, opts={}) => api(path, {...opts, token});


/* ---------- printing billets (cuisine / bar / caisse / serveur-client) ---------- */
let knownTickets = [];
const printedLocal = new Set(JSON.parse(localStorage.getItem("printed-tickets") || "[]"));
const isPrinted = t => !!t.printed_at || printedLocal.has(t.id);
const printLabel = t => isPrinted(t) ? "🖨 Réimprimer" : "🖨 Imprimer";
const KIND_ORDER = {cuisine:0, bar:1, caisse:2, serveur:3};
const billetTitle = k => ({cuisine:"CUISINE", bar:"BAR", caisse:"CAISSE",
  serveur:"SERVEUR / CLIENT"})[k] || k.toUpperCase();

/* Group tickets of one order round: same order, created within 10 s. */
function ticketRounds(tickets) {
  const rounds = [];
  for (const t of [...tickets].sort((a,b) => a.id - b.id)) {
    const r = rounds.find(r => r.order_id === t.order_id &&
      Math.abs(new Date(t.created_at) - new Date(r.created_at)) < 10000);
    if (r) r.tickets.push(t);
    else rounds.push({key:`${t.order_id}-${t.id}`, order_id:t.order_id,
                      created_at:t.created_at, tickets:[t]});
  }
  return rounds;
}

function billetHTML(t, priceByOrderItem) {
  const when = new Date(t.created_at).toLocaleString("fr-FR",
    {day:"2-digit", month:"2-digit", year:"numeric", hour:"2-digit", minute:"2-digit"});
  const priced = t.kind === "serveur" || t.kind === "caisse";
  const total = t.items.reduce((sum, i) =>
    sum + (priceByOrderItem[i.order_item_id] || 0) * i.quantity, 0);
  return `<div class="billet">
    <div class="kind">*** ${billetTitle(t.kind)} ***</div>
    <div class="tableno">TABLE N° ${t.table_number}</div>
    <div class="meta">${zoneLabel(t.zone)}<br>Serveur : ${esc(t.waiter_name)}<br>${when}</div>
    <div class="rule"></div>
    ${t.items.map(i => `
      <div class="line"><span>${i.quantity} × ${esc(i.name)}</span>
      ${priced ? `<span>${mad((priceByOrderItem[i.order_item_id] || 0) * i.quantity)}</span>` : ""}</div>
      ${i.note ? `<div class="note">(${esc(i.note)})</div>` : ""}`).join("")}
    <div class="rule"></div>
    ${priced ? `<div class="total"><span>TOTAL</span><span>${mad(total)}</span></div>` : ""}
    <div class="foot">Commande #${t.order_id} · Billet #${t.id}</div>
  </div>`;
}

/* Print ALL billets of a round in one job: cuisine, bar, caisse, then
   serveur/client last. window.print() runs from the button click. */
async function printBillets(ticketIds, btn=null) {
  if (!ticketIds.length) throw new Error("Aucun billet à imprimer");
  if (btn) btn.disabled = true;
  try {
    const tickets = await Promise.all(ticketIds.map(async id =>
      knownTickets.find(t => t.id === id) || call(`/tickets/${id}`)));
    const priceByOrderItem = {};
    for (const orderId of [...new Set(tickets.map(t => t.order_id))]) {
      const order = await call(`/orders/${orderId}`);
      order.items.forEach(i => priceByOrderItem[i.id] = i.price);
    }
    const sorted = [...tickets].sort((a,b) => KIND_ORDER[a.kind] - KIND_ORDER[b.kind]);
    $("#print-area").innerHTML =
      sorted.map(t => billetHTML(t, priceByOrderItem)).join("");
    window.print();
    // Stamp printed state (backend first, local cache for instant UI).
    tickets.forEach(t => { printedLocal.add(t.id); t.printed_at = new Date().toISOString(); });
    localStorage.setItem("printed-tickets", JSON.stringify([...printedLocal]));
    try { await call("/tickets/printed", {method:"POST", body:{ticket_ids:ticketIds}}); }
    catch { /* local cache already updated; backend stamp retries next print */ }
    toast("Billets envoyés à l'impression");
    if (currentView === "caisse") loadRecentTickets().catch(()=>{});
    if (currentView === "cuisine") loadTickets("cuisine").catch(()=>{});
    if (currentView === "bar") loadTickets("bar").catch(()=>{});
  } finally { if (btn) btn.disabled = false; }
}

/* ---------- receipt (ticket de caisse) after Encaisser ---------- */
/* Snapshot built from the order + payment response, so the popup stays
   correct even though the order leaves the Commande panel / table frees. */
function receiptFromOrder(order, payment) {
  const subtotal = order.total;
  const discount = payment?.discount || 0;
  return {
    orderId: order.id, table_number: order.table_number, zone: order.zone,
    waiter_name: order.waiter_name,
    date: payment?.created_at || order.paid_at || new Date().toISOString(),
    items: order.items.map(i => ({name: i.name, quantity: i.quantity,
                                   price: i.price, note: i.note})),
    subtotal, discount, totalPaid: Math.round((subtotal - discount) * 100) / 100,
    method: payment?.method || null,
    amountReceived: payment?.amount ?? null,
    change: payment?.change_given ?? null,
  };
}
const receiptWhen = r => new Date(r.date).toLocaleString("fr-FR",
  {day:"2-digit", month:"2-digit", year:"numeric", hour:"2-digit", minute:"2-digit"});
const methodLabel = m => m === "card" ? "Carte" : "Espèces";

function receiptText(r) {
  const line = "-".repeat(32);
  const rows = [
    "        Café POS", "     Ticket de caisse", line,
    `TABLE N° ${r.table_number} · ${zoneLabel(r.zone)}`,
    `Serveur : ${r.waiter_name}`, receiptWhen(r), line,
    ...r.items.flatMap(i => [
      `${i.quantity} x ${i.name}`.padEnd(22) + mad(i.price * i.quantity).padStart(10),
      ...(i.note ? [`   (${i.note})`] : []),
    ]),
    line,
    `Sous-total`.padEnd(22) + mad(r.subtotal).padStart(10),
    ...(r.discount ? [`Remise`.padEnd(22) + `-${mad(r.discount)}`.padStart(10)] : []),
    `TOTAL PAYÉ`.padEnd(22) + mad(r.totalPaid).padStart(10),
  ];
  if (r.method) rows.push(`Paiement : ${methodLabel(r.method)}`);
  if (r.method === "cash" && r.amountReceived != null) {
    rows.push(`Montant reçu`.padEnd(22) + mad(r.amountReceived).padStart(10));
    rows.push(`Monnaie rendue`.padEnd(22) + mad(r.change || 0).padStart(10));
  }
  rows.push(line, `Commande #${r.orderId}`, "Merci de votre visite !");
  return rows.join("\n") + "\n";
}

function downloadReceipt(r) {
  const d = new Date(r.date), pad = n => String(n).padStart(2, "0");
  const name = `ticket-table${r.table_number}-${d.getFullYear()}${pad(d.getMonth() + 1)}${pad(d.getDate())}-${pad(d.getHours())}${pad(d.getMinutes())}.txt`;
  const url = URL.createObjectURL(
    new Blob([receiptText(r)], {type: "text/plain;charset=utf-8"}));
  const a = document.createElement("a");
  a.href = url; a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  toast("Ticket téléchargé");
}

function printReceipt(r) {
  /* Same 80mm thermal layout as the billets; only #print-area prints. */
  $("#print-area").innerHTML = `<div class="billet">
    <div class="kind">Café POS</div>
    <div class="meta">Ticket de caisse</div>
    <div class="tableno">TABLE N° ${r.table_number}</div>
    <div class="meta">${zoneLabel(r.zone)}<br>Serveur : ${esc(r.waiter_name)}<br>${receiptWhen(r)}</div>
    <div class="rule"></div>
    ${r.items.map(i => `
      <div class="line"><span>${i.quantity} × ${esc(i.name)}</span>
      <span>${mad(i.price * i.quantity)}</span></div>
      ${i.note ? `<div class="note">(${esc(i.note)})</div>` : ""}`).join("")}
    <div class="rule"></div>
    <div class="line"><span>Sous-total</span><span>${mad(r.subtotal)}</span></div>
    ${r.discount ? `<div class="line"><span>Remise</span><span>-${mad(r.discount)}</span></div>` : ""}
    <div class="total"><span>TOTAL PAYÉ</span><span>${mad(r.totalPaid)}</span></div>
    ${r.method ? `<div class="line"><span>Paiement</span><span>${methodLabel(r.method)}</span></div>` : ""}
    ${r.method === "cash" && r.amountReceived != null ? `
      <div class="line"><span>Montant reçu</span><span>${mad(r.amountReceived)}</span></div>
      <div class="line"><span>Monnaie rendue</span><span>${mad(r.change || 0)}</span></div>` : ""}
    <div class="foot">Commande #${r.orderId}<br>Merci de votre visite !</div>
  </div>`;
  window.print();
}

/* Popup shown right after a successful Encaisser. Realtime updates keep
   running behind it; Fermer / Échap / backdrop click dismiss it. */
function showReceiptModal(r) {
  const overlay = $("#overlay"), box = $("#modal-box");
  box.innerHTML = `
    <h2>🧾 Ticket de caisse</h2>
    <div class="receipt-paper">
      <div class="receipt-brand">Café <span class="receipt-pos">POS</span></div>
      <div class="receipt-tableno">TABLE N° ${r.table_number}</div>
      <div class="receipt-meta">${zoneLabel(r.zone)} · Serveur : ${esc(r.waiter_name)}<br>${receiptWhen(r)}</div>
      <div class="receipt-rule"></div>
      ${r.items.map(i => `
        <div class="receipt-line"><span>${i.quantity} × ${esc(i.name)}${i.note ?
          ` <em>(${esc(i.note)})</em>` : ""}</span><span>${mad(i.price * i.quantity)}</span></div>`).join("")}
      <div class="receipt-rule"></div>
      <div class="receipt-line"><span>Sous-total</span><span>${mad(r.subtotal)}</span></div>
      ${r.discount ? `<div class="receipt-line"><span>Remise</span><span>-${mad(r.discount)}</span></div>` : ""}
      <div class="receipt-total"><span>TOTAL PAYÉ</span><span>${mad(r.totalPaid)}</span></div>
      ${r.method ? `<div class="receipt-line"><span>Paiement</span><span>${methodLabel(r.method)}</span></div>` : ""}
      ${r.method === "cash" && r.amountReceived != null ? `
        <div class="receipt-line"><span>Montant reçu</span><span>${mad(r.amountReceived)}</span></div>
        <div class="receipt-line"><span>Monnaie rendue</span><span>${mad(r.change || 0)}</span></div>` : ""}
      <div class="receipt-foot">Commande #${r.orderId} · Merci de votre visite !</div>
    </div>
    <div class="actions receipt-actions">
      <button class="btn primary" id="receipt-print">🖨 Imprimer</button>
      <button class="btn" id="receipt-download">⬇ Télécharger</button>
      <button class="btn" id="receipt-close">Fermer</button>
    </div>`;
  overlay.classList.add("open");
  const close = () => {
    overlay.classList.remove("open"); box.innerHTML = "";
    document.removeEventListener("keydown", onKey);
  };
  const onKey = e => { if (e.key === "Escape") close(); };
  document.addEventListener("keydown", onKey);
  overlay.onclick = e => { if (e.target === overlay) close(); };
  $("#receipt-close").onclick = close;
  $("#receipt-print").onclick = () => printReceipt(r);
  $("#receipt-download").onclick = () => downloadReceipt(r);
  $("#receipt-print").focus();
}

/* ---------- cashier code gate ---------- */
const CASHIER_CODE_ICONS = {
  shield: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3 5 5.8v5.4c0 4.6 3 7.8 7 9.8 4-2 7-5.2 7-9.8V5.8Z"/><path d="m9 11.8 2.1 2.1L15.4 9.6"/></svg>',
  lock: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="5" y="10.5" width="14" height="9.5" rx="2"/><path d="M8 10.5V8a4 4 0 0 1 8 0v2.5"/><circle cx="12" cy="15.2" r="1.15" fill="currentColor" stroke="none"/></svg>',
  eye: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2.5 12S6 5 12 5s9.5 7 9.5 7-3.5 7-9.5 7-9.5-7-9.5-7Z"/><circle cx="12" cy="12" r="3"/></svg>',
  eyeOff: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 4l16 16"/><path d="M9.9 5.2A9.6 9.6 0 0 1 12 5c6 0 9.5 7 9.5 7a17.6 17.6 0 0 1-3 3.9M6 8A16.9 16.9 0 0 0 2.5 12S6 19 12 19c1.5 0 2.9-.4 4.1-1"/></svg>',
  close: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18"/></svg>',
  arrow: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 12h15M13.5 6l6 6-6 6"/></svg>',
  backspace: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9.5 5H20a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H9.5L3 12Z"/><path d="m12 9.5 5 5M17 9.5l-5 5"/></svg>',
};

/* Target-section pill derived from the existing call-site titles, so the
   gate stays one reusable modal (Stock / Rapports / Réglages, session
   opening, waiter-password reveal/change). */
function cashierCodeSection(title) {
  const dashed = String(title).match(/—\s*(.+)$/);
  if (dashed) return dashed[1].trim();
  if (/mot de passe serveur/i.test(title)) return "Mot de passe serveur";
  if (/session caisse/i.test(title)) return "Session caisse";
  return null;
}

/* Asks the cashier code in the PIN modal and verifies it exactly as
   before (POST /auth/cashier/login, token in sessionStorage). Resolves
   with the code on success, null on cancel. A wrong code shakes and
   stays open for retry instead of closing. */
function askCashierCode(title="Code caissier") {
  return new Promise(resolve => {
    const overlay = $("#overlay"), box = $("#modal-box");
    const section = cashierCodeSection(title);
    const keys = ["1","2","3","4","5","6","7","8","9","clear","0","back"];
    box.innerHTML = `
      <div class="cashier-code-head">
        <span class="cashier-code-badge">${CASHIER_CODE_ICONS.shield}</span>
        <div class="cashier-code-heading">
          <div class="cashier-code-title-row">
            <h2 id="cashier-code-title">Code caissier</h2>
            ${section ? `<span class="cashier-code-section">${esc(section)}</span>` : ""}
          </div>
          <p class="cashier-code-subtitle">Entrez votre code PIN personnel pour accéder à cette section.</p>
        </div>
        <button type="button" class="cashier-code-close" id="cashier-code-close"
          aria-label="Fermer" title="Fermer">${CASHIER_CODE_ICONS.close}</button>
      </div>
      <form id="cashier-code-form" novalidate>
        <div class="cashier-code-field" id="cashier-code-field">
          <span class="cashier-code-lock">${CASHIER_CODE_ICONS.lock}</span>
          <input id="cashier-code-input" name="code" type="password"
            autocomplete="off" autocapitalize="off" spellcheck="false"
            placeholder="••••••" aria-label="Code caissier"
            aria-describedby="cashier-code-error">
          <button type="button" class="cashier-code-eye" id="cashier-code-eye"
            aria-label="Afficher le code" aria-pressed="false" title="Afficher le code">
            ${CASHIER_CODE_ICONS.eye}</button>
        </div>
        <p class="cashier-code-error" id="cashier-code-error" role="alert" aria-live="polite"></p>
        <div class="cashier-code-keypad" aria-label="Clavier numérique">
          ${keys.map(k => k === "clear"
            ? `<button type="button" class="cashier-code-key utility" data-key="clear">Effacer</button>`
            : k === "back"
            ? `<button type="button" class="cashier-code-key utility" data-key="back"
                 aria-label="Supprimer le dernier caractère" title="Supprimer">${CASHIER_CODE_ICONS.backspace}</button>`
            : `<button type="button" class="cashier-code-key" data-key="${k}">${k}</button>`).join("")}
        </div>
        <div class="cashier-code-actions">
          <button type="button" class="cashier-code-cancel" id="cashier-code-cancel">Annuler</button>
          <button type="submit" class="cashier-code-submit" id="cashier-code-submit">
            <span>Entrer</span>${CASHIER_CODE_ICONS.arrow}</button>
        </div>
      </form>`;
    overlay.classList.add("open", "cashier-code-overlay");
    box.classList.add("cashier-code-modal");
    box.setAttribute("role", "dialog");
    box.setAttribute("aria-modal", "true");
    box.setAttribute("aria-labelledby", "cashier-code-title");

    const input = $("#cashier-code-input"), field = $("#cashier-code-field");
    const error = $("#cashier-code-error"), submit = $("#cashier-code-submit");
    const eye = $("#cashier-code-eye");
    let busy = false, settled = false;

    const done = value => {
      if (settled) return;
      settled = true;
      document.removeEventListener("keydown", onKey, true);
      overlay.classList.remove("open", "cashier-code-overlay");
      box.classList.remove("cashier-code-modal");
      box.removeAttribute("role");
      box.removeAttribute("aria-modal");
      box.removeAttribute("aria-labelledby");
      box.innerHTML = "";
      overlay.onclick = null;
      resolve(value);
    };
    const cancel = () => { if (!busy) done(null); };
    const onKey = e => {
      if (e.key === "Escape") { e.preventDefault(); cancel(); return; }
      if (e.key !== "Tab") return;
      const focusable = $$("button:not(:disabled),input:not(:disabled)", box)
        .filter(el => el.offsetParent !== null);
      if (!focusable.length) return;
      const first = focusable[0], last = focusable[focusable.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault(); last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault(); first.focus();
      }
    };
    document.addEventListener("keydown", onKey, true);
    overlay.onclick = e => { if (e.target === overlay) cancel(); };
    $("#cashier-code-close").onclick = cancel;
    $("#cashier-code-cancel").onclick = cancel;

    const clearError = () => {
      field.classList.remove("error");
      error.textContent = "";
      input.removeAttribute("aria-invalid");
    };
    const showError = message => {
      error.textContent = message;
      input.setAttribute("aria-invalid", "true");
      field.classList.remove("error", "shake");
      void field.offsetWidth; /* restart the shake animation */
      field.classList.add("error", "shake");
    };
    input.addEventListener("input", clearError);

    eye.onclick = () => {
      const reveal = input.type === "password";
      input.type = reveal ? "text" : "password";
      eye.innerHTML = reveal ? CASHIER_CODE_ICONS.eyeOff : CASHIER_CODE_ICONS.eye;
      eye.setAttribute("aria-pressed", String(reveal));
      eye.setAttribute("aria-label", reveal ? "Masquer le code" : "Afficher le code");
      eye.title = reveal ? "Masquer le code" : "Afficher le code";
      input.focus();
      input.setSelectionRange(input.value.length, input.value.length);
    };

    /* Touch keypad appends digits; the physical keyboard still accepts
       any characters (the code can be changed to a non-numeric one). */
    $$(".cashier-code-key", box).forEach(btn => btn.onclick = () => {
      if (busy) return;
      const k = btn.dataset.key;
      if (k === "clear") input.value = "";
      else if (k === "back") input.value = input.value.slice(0, -1);
      else input.value += k;
      clearError();
      input.focus();
      input.setSelectionRange(input.value.length, input.value.length);
    });

    const setBusy = value => {
      busy = value;
      input.disabled = value;
      eye.disabled = value;
      $("#cashier-code-close").disabled = value;
      $("#cashier-code-cancel").disabled = value;
      $$(".cashier-code-key", box).forEach(b => b.disabled = value);
      submit.disabled = value;
      submit.innerHTML = value
        ? `<span class="cashier-code-spinner" aria-hidden="true"></span><span>Vérification…</span>`
        : `<span>Entrer</span>${CASHIER_CODE_ICONS.arrow}`;
    };

    $("#cashier-code-form").onsubmit = async e => {
      e.preventDefault();
      if (busy) return;
      const code = input.value;
      if (!code) {
        showError("Entrez votre code caissier");
        input.focus();
        return;
      }
      clearError();
      setBusy(true);
      try {
        const r = await api("/auth/cashier/login", {method:"POST", body:{code}});
        token = r.token;
        sessionStorage.setItem("cashier-token", token);
        setCashierUnlocked(true);
        connectLive();
        done(code);
      } catch (err) {
        setBusy(false);
        showError(err.status === 401
          ? "Code incorrect, veuillez réessayer" : err.message);
        input.value = "";
        input.focus();
        input.select();
      }
    };

    input.focus();
  });
}
async function ensureSession() {
  if (token) {
    try { await call("/auth/me"); return true; }
    catch { token = null; setCashierUnlocked(false); }
  }
  return !!(await askCashierCode("Ouvrir la session caisse"));
}

/* ---------- navigation ---------- */
$$("#nav button").forEach(btn => btn.onclick = () => showView(btn.dataset.view));
async function showView(view) {
  if (PROTECTED.includes(view) && !cashierUnlocked) {
    // Code asked once; after that Stock / Rapports / Réglages open freely
    // until the page is reloaded.
    if (!(await askCashierCode(`Code caissier — ${btnLabel(view)}`))) return;
  } else if (!(await ensureSession())) return;
  currentView = view;
  $$("#nav button").forEach(b => b.classList.toggle("active", b.dataset.view === view));
  $$("section.view").forEach(s => s.classList.toggle("active", s.id === `view-${view}`));
  loaders[view] && loaders[view]().catch(e => toast(e.message, true));
}
const btnLabel = v => ({stock:"Stock", rapports:"Rapports", reglages:"Réglages"})[v] || v;

/* ---------- realtime ---------- */
function connectLive() {
  if (ws) ws.close();
  ws = connectWS(token, ev => {
    $("#ws-state").textContent = "en direct";
    $("#ws-state").className = "badge ok";
    if (ev.type === "tickets_printed") {
      if (currentView === "caisse") loadRecentTickets().catch(()=>{});
      if (currentView === "cuisine") loadTickets("cuisine").catch(()=>{});
      if (currentView === "bar") loadTickets("bar").catch(()=>{});
    }
    if (["order_created","table_status","order_paid"]
        .includes(ev.type) && currentView === "caisse") loadCaisse().catch(()=>{});
    if (["shift_started","shift_ended"].includes(ev.type)
        && currentView === "serveur") loadServeur().catch(()=>{});
    if (["order_created","ticket_status","ticket_ready"].includes(ev.type)) {
      if (currentView === "cuisine") loadTickets("cuisine").catch(()=>{});
      if (currentView === "bar") loadTickets("bar").catch(()=>{});
      if (currentView === "caisse") loadRecentTickets().catch(()=>{});
    }
    if (ev.type === "stock_low") toast(`Stock faible : ${ev.payload.name}`, true);
    if (ev.type === "print_failed")
      toast(ev.payload.message ||
        `Échec impression ${ev.payload.printer} : ${ev.payload.error || ""}`, true);
    if (ev.type === "print_done") {
      if (currentView === "cuisine") loadTickets("cuisine").catch(()=>{});
      if (currentView === "bar") loadTickets("bar").catch(()=>{});
      if (currentView === "caisse") loadRecentTickets().catch(()=>{});
    }
  });
}

/* ---------- Caisse: tables + order/payment + recent tickets ---------- */
async function loadCaisse() {
  const [tables, orders] = await Promise.all([
    call("/tables"), call("/orders/open")]);
  /* Commande panel = unpaid (open) orders only, oldest first so new
     orders stack downward. Paid orders live in Derniers tickets. */
  openOrders = orders.sort((a, b) => a.id - b.id);
  if (selectedOrderId != null &&
      !openOrders.some(o => o.id === selectedOrderId)) {
    selectedOrderId = null; selectedTableId = null; payState = null;
  }
  renderTables(tables);
  renderCommande();
  await loadRecentTickets();
}
/* ---------- Serveur: serveurs en service (shifts) ---------- */
async function loadServeur() {
  const [waiters, shifts] = await Promise.all([
    api("/waiters"), api("/shifts/active")]);
  renderShifts(waiters, shifts);
}
let allTables = [];
let tableFilter = "all";
let selectedTableId = null;
let openOrders = [];        // unpaid orders shown in the Commande panel
let selectedOrderId = null; // order selected for payment
let payState = null;        // {orderId, discount, amount, method} kept across re-renders
const ICON_USERS = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"
  stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
  <circle cx="9" cy="8.5" r="3.2"/><path d="M3.5 19.5c.6-3 2.8-4.6 5.5-4.6s4.9 1.6 5.5 4.6"/>
  <path d="M16 5.6a3.2 3.2 0 0 1 0 5.8M17.8 15.2c1.5.7 2.4 2.1 2.7 4.3"/></svg>`;
const ICON_CLOCK = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"
  stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
  <circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/></svg>`;
const elapsedLabel = iso => {
  const mins = Math.max(0, Math.floor((Date.now() - new Date(iso)) / 60000));
  if (mins < 1) return "à l'instant";
  if (mins < 60) return `${mins} min`;
  return `${Math.floor(mins / 60)} h ${String(mins % 60).padStart(2, "0")}`;
};
function renderTables(tables) {
  allTables = tables;
  const free = tables.filter(t => t.status !== "occupied").length;
  const occ = tables.length - free;
  const counts = {all:`Toutes (${tables.length})`, free:`Libres (${free})`,
                  occupied:`Occupées (${occ})`};
  $$("#caisse-filters button").forEach(b => {
    b.textContent = counts[b.dataset.filter];
    const on = b.dataset.filter === tableFilter;
    b.classList.toggle("active", on);
    b.setAttribute("aria-pressed", String(on));
  });
  const shown = tables.filter(t => tableFilter === "all" ||
    (tableFilter === "free" ? t.status !== "occupied" : t.status === "occupied"));
  $("#tables-plan").innerHTML = ["salle","terrasse"].map(zone => {
    const zoneTables = shown.filter(t => t.zone === zone);
    if (!zoneTables.length) return "";
    const zoneTotal = tables.filter(t => t.zone === zone).length;
    return `
    <div class="zone-head">
      <span class="zone-title">${zoneLabel(zone)}</span>
      <span class="zone-rule" aria-hidden="true"></span>
      <span class="zone-count">${zoneTotal} table${zoneTotal > 1 ? "s" : ""}</span>
    </div>
    <div class="tables">${zoneTables.map(t => {
      const occupied = t.status === "occupied";
      return `
      <button type="button" class="c-table-card ${occupied ? "occupied" : "free"}${t.id === selectedTableId ? " selected" : ""}"
              data-table="${t.id}" data-order="${t.open_order_id ?? ""}"
              aria-label="Table N° ${t.number}, ${occupied ? "Occupée" : "Libre"}">
        <span class="card-top">
          <span class="num">N° ${t.number}</span>
          <span class="status-dot" aria-hidden="true"></span>
        </span>
        <span class="card-meta">${ICON_USERS}<span>${t.capacity} places</span></span>
        ${occupied && t.open_order_created_at ? `
        <span class="card-meta elapsed">${ICON_CLOCK}
          <span data-since="${esc(t.open_order_created_at)}">${elapsedLabel(t.open_order_created_at)}</span>
        </span>` : ""}
        <span class="card-foot">
          <span class="status-pill ${occupied ? "occupied" : "free"}">${occupied ? "Occupée" : "Libre"}</span>
          ${occupied ? `<span class="card-total">${mad(t.open_order_total ?? 0)}</span>` : ""}
        </span>
      </button>`;
    }).join("")}
    </div>`;
  }).join("") || `<p class="empty">${tables.length
    ? "Aucune table dans ce filtre." : "Aucune table."}</p>`;
  $$("#tables-plan .c-table-card").forEach(c => c.onclick = () =>
    c.dataset.order ? showOrder(+c.dataset.order)
                    : toast("Table libre — la commande vient de l'app serveur."));
}
$$("#caisse-filters button").forEach(b => b.onclick = () => {
  tableFilter = b.dataset.filter;
  renderTables(allTables);
});
/* Keep occupied timers ticking without a refetch. */
setInterval(() => {
  if (currentView !== "caisse") return;
  $$("#tables-plan [data-since], #order-panel [data-since]").forEach(el =>
    el.textContent = elapsedLabel(el.dataset.since));
}, 30000);
const ICON_SUN = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"
  stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
  <circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>`;
const ICON_PIN = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"
  stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
  <path d="M12 21s-7-5.5-7-11a7 7 0 0 1 14 0c0 5.5-7 11-7 11Z"/><circle cx="12" cy="10" r="2.6"/></svg>`;
const ICON_PLAY = `<svg viewBox="0 0 24 24" fill="currentColor" stroke="currentColor" stroke-width="1.9"
  stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
  <path d="M7 4.5v15l13-7.5Z"/></svg>`;
const ICON_LOGOUT = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"
  stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
  <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><path d="m16 17 5-5-5-5M21 12H9"/></svg>`;
const capName = n => n ? n.charAt(0).toUpperCase() + n.slice(1) : n;
function renderShifts(waiters, shifts) {
  const byWaiter = Object.fromEntries(shifts.map(s => [s.waiter_id, s]));
  const active = waiters.filter(w => w.active);
  const onShift = active.filter(w => byWaiter[w.id]);
  const standby = active.filter(w => !byWaiter[w.id]);
  $("#roster-summary").textContent =
    `${onShift.length} en service · ${standby.length} disponible${standby.length > 1 ? "s" : ""}`;
  const row = w => {
    const shift = byWaiter[w.id];
    const initial = esc(w.name.slice(0,1).toUpperCase());
    if (shift) return `
    <div class="roster-row active">
      <span class="roster-avatar">${initial}<span class="roster-dot" aria-hidden="true"></span></span>
      <div class="roster-main">
        <div class="roster-name-row">
          <span class="roster-name">${esc(capName(w.name))}</span>
          <span class="roster-badge">En service</span>
        </div>
        <div class="roster-meta">
          <span class="roster-zone">${shift.zone === "terrasse" ? ICON_SUN : ICON_PIN}${zoneLabel(shift.zone)}</span>
          <span>depuis ${timeOf(shift.started_at)} · ${elapsedLabel(shift.started_at)}</span>
        </div>
      </div>
      <button type="button" class="roster-end" data-end-shift="${shift.id}">${ICON_LOGOUT}Terminer</button>
    </div>`;
    return `
    <div class="roster-row standby">
      <span class="roster-avatar muted">${initial}</span>
      <div class="roster-main">
        <div class="roster-name-row"><span class="roster-name">${esc(capName(w.name))}</span></div>
        <div class="roster-meta"><span>Pas encore en service</span></div>
      </div>
      <div class="roster-actions">
        <div class="zone-toggle" role="group" aria-label="Zone de ${esc(capName(w.name))}"
             data-zone-toggle="${w.id}" data-zone="terrasse">
          <button type="button" data-zone-choice="terrasse" class="active" aria-pressed="true">${ICON_SUN}Terrasse</button>
          <button type="button" data-zone-choice="salle" aria-pressed="false">${ICON_PIN}Salle</button>
        </div>
        <button type="button" class="roster-start" data-start-shift="${w.id}">${ICON_PLAY}Démarrer</button>
      </div>
    </div>`;
  };
  $("#shifts-panel").innerHTML =
    [...onShift, ...standby].map(row).join("")
    || '<p class="muted">Aucun serveur — ajoutez-en dans Réglages.</p>';
  $$("[data-zone-toggle]").forEach(toggle => {
    $$("[data-zone-choice]", toggle).forEach(b => b.onclick = () => {
      toggle.dataset.zone = b.dataset.zoneChoice;
      $$("[data-zone-choice]", toggle).forEach(x => {
        const on = x === b;
        x.classList.toggle("active", on);
        x.setAttribute("aria-pressed", String(on));
      });
    });
  });
  $$("[data-start-shift]").forEach(b => b.onclick = async () => {
    try {
      await call("/shifts/start", {method:"POST", body:{
        waiter_id:+b.dataset.startShift,
        zone:$(`[data-zone-toggle="${b.dataset.startShift}"]`).dataset.zone}});
      toast("Service démarré"); loadServeur();
    } catch (e) { toast(e.message, true); }
  });
  $$("[data-end-shift]").forEach(b => b.onclick = async () => {
    try {
      await call(`/shifts/${b.dataset.endShift}/end`, {method:"POST"});
      toast("Service terminé"); loadServeur();
    } catch (e) { toast(e.message, true); }
  });
}
const ICON_RECEIPT = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75"
  stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
  <path d="M6 2.8h12V21l-2-1.4L14 21l-2-1.4L10 21l-2-1.4L6 21Z"/>
  <path d="M9 7.5h6M9 11.5h6M9 15.5h3.5"/></svg>`;
function renderOrderEmpty() {
  /* Clear the payment selection; the panel keeps listing unpaid orders. */
  selectedOrderId = null;
  selectedTableId = null;
  payState = null;
  renderCommande();
  if (allTables.length) renderTables(allTables);
}
function selectOrder(orderId, scroll = true) {
  if (selectedOrderId !== orderId) payState = null;
  selectedOrderId = orderId;
  const o = openOrders.find(x => x.id === orderId);
  selectedTableId = o ? o.table_id : null;
  if (allTables.length) renderTables(allTables);
  renderCommande();
  if (scroll) {
    const card = $(`#order-panel [data-unpaid="${orderId}"]`);
    if (card) card.scrollIntoView({block: "nearest", behavior: "smooth"});
  }
}
async function showOrder(orderId) {
  /* Occupied-table click: select that table's unpaid order in the panel. */
  if (!openOrders.some(o => o.id === orderId)) {
    const o = await call(`/orders/${orderId}`);
    if (o.status !== "open") { toast("Commande déjà encaissée."); return; }
    openOrders = [...openOrders, o].sort((a, b) => a.id - b.id);
  }
  selectOrder(orderId);
}
/* Commande panel: ONLY unpaid orders, stacked downward in a fixed-height
   panel with its own scrollbar. Payment controls for the selected order
   stay pinned at the panel bottom while the list scrolls above them.
   Once paid, the order leaves this list and joins Derniers tickets. */
function renderCommande() {
  const panel = $("#order-panel");
  const prevScroll = panel.querySelector(".unpaid-list")?.scrollTop || 0;
  const selected = openOrders.find(o => o.id === selectedOrderId) || null;
  const pay = selected && payState && payState.orderId === selected.id
    ? payState
    : selected ? {orderId: selected.id, discount: 0,
                  amount: selected.total, method: "cash"} : null;
  panel.innerHTML = `
    <div class="order-head">
      <span class="order-head-icon">${ICON_RECEIPT}</span>
      <h2>Commande</h2>
      ${openOrders.length ? `<span class="order-table-badge">${openOrders.length} à payer</span>` : ""}
    </div>
    ${openOrders.length ? `
    <div class="unpaid-list" aria-label="Commandes non payées">
      ${openOrders.map(o => {
        const isSel = o.id === selectedOrderId;
        return `
      <button type="button" class="unpaid-card${isSel ? " selected" : ""}"
              data-unpaid="${o.id}" aria-pressed="${isSel}"
              aria-label="Table N° ${o.table_number}, ${mad(o.total)} à payer">
        <span class="unpaid-top">
          <span class="unpaid-tableno">TABLE N° ${o.table_number}</span>
          <span class="unpaid-total">${mad(o.total)}</span>
        </span>
        <span class="unpaid-meta">${zoneLabel(o.zone)} · Serveur : ${esc(o.waiter_name)} ·
          ${timeOf(o.created_at)} · <span data-since="${esc(o.created_at)}">${elapsedLabel(o.created_at)}</span>
          ${o.source === "client_qr" ? `<span class="badge qr">Commande client QR</span>` : ""}</span>
        ${isSel ? `<span class="order-items">${o.items.map(i => `
          <span class="order-item">
            <span class="order-item-qty">${i.quantity} ×</span>
            <span class="order-item-name">${esc(i.name)}${i.note ? `<span class="order-item-note">(${esc(i.note)})</span>` : ""}</span>
            <span class="badge neutral">${destLabel(i.destination)}</span>
            <span class="order-item-price">${mad(i.price * i.quantity)}</span>
          </span>`).join("")}
        </span>` : `<span class="unpaid-items">${o.items.map(i =>
          `${i.quantity} × ${esc(i.name)}`).join(", ")}</span>`}
      </button>`;
      }).join("")}
    </div>
    ${selected ? `
    <div class="order-pay-block">
      <p class="muted small order-meta">TABLE N° ${selected.table_number} ·
        commande #${selected.id} · Total <strong>${mad(selected.total)}</strong></p>
      <div class="order-pay">
        <label>Remise (DH)
          <input type="number" id="pay-discount" min="0" step="0.5" value="${pay.discount}"></label>
        <label>Montant reçu (DH)
          <input type="number" id="pay-amount" min="0" step="0.5" value="${pay.amount}"></label>
        <label>Moyen de paiement
          <select id="pay-method">
            <option value="cash"${pay.method === "cash" ? " selected" : ""}>Espèces</option>
            <option value="card"${pay.method === "card" ? " selected" : ""}>Carte</option>
          </select></label>
        <p class="muted order-change" id="pay-change"></p>
      </div>
      <div class="order-actions">
        <button class="btn primary encaisser-btn" id="pay-btn">Encaisser</button>
        <button class="btn danger" id="cancel-order">Annuler</button>
      </div>
    </div>` : `
    <p class="order-pay-hint">Cliquez sur une commande pour l'encaisser.</p>`}
    ` : `
    <div class="order-empty">
      <span class="order-empty-icon">${ICON_RECEIPT}</span>
      <p class="order-empty-title">Aucune commande à payer</p>
      <p class="muted">Les commandes non payées apparaîtront ici.
        Une fois encaissées, elles passent dans Derniers tickets.</p>
    </div>`}`;
  const list = panel.querySelector(".unpaid-list");
  if (list) list.scrollTop = prevScroll;
  $$("#order-panel [data-unpaid]").forEach(c => c.onclick = () =>
    selectOrder(+c.dataset.unpaid, false));
  if (!selected) return;
  const o = selected;
  const updateChange = () => {
    payState = {orderId: o.id,
                discount: +$("#pay-discount").value || 0,
                amount: +$("#pay-amount").value || 0,
                method: $("#pay-method").value};
    const due = o.total - payState.discount;
    const change = payState.amount - due;
    $("#pay-change").textContent = change >= 0
      ? `À payer : ${mad(due)} · Monnaie : ${mad(change)}`
      : `À payer : ${mad(due)} · manque ${mad(-change)}`;
  };
  $("#pay-discount").oninput = $("#pay-amount").oninput = updateChange;
  $("#pay-method").onchange = updateChange;
  updateChange();
  $("#pay-btn").onclick = async () => {
    const btn = $("#pay-btn");
    btn.disabled = true;
    try {
      const p = await call("/payments", {method: "POST", body: {
        order_id: o.id, amount: +$("#pay-amount").value,
        discount: +$("#pay-discount").value || 0, method: $("#pay-method").value}});
      toast(`Encaissé · monnaie à rendre : ${mad(p.change_given)}`);
      const receipt = receiptFromOrder(o, p);  // snapshot before reload
      selectedOrderId = null; selectedTableId = null; payState = null;
      loadCaisse();  // paid order leaves Commande, joins Derniers tickets
      showReceiptModal(receipt);  // ticket pops up: imprimer / télécharger
    } catch (e) { toast(e.message, true); btn.disabled = false; }
  };
  $("#cancel-order").onclick = async () => {
    if (!(await confirmAction(`Annuler la commande de la table N° ${o.table_number} ?`))) return;
    try {
      await call(`/orders/${o.id}/cancel`, {method: "POST"});
      toast("Commande annulée");
      selectedOrderId = null; selectedTableId = null; payState = null;
      loadCaisse();
    } catch (e) { toast(e.message, true); }
  };
}
/* Derniers tickets: PAID orders only (unpaid ones live in the Commande
   panel), ONE card per order round — the caisse bill ticket.
   Representative = serveur/client ticket (full items), labelled "Caisse";
   bar/cuisine/caisse billets of the same round never create extra cards. */
function billTicket(round) {
  return round.tickets.find(t => t.kind === "serveur")
      || round.tickets.find(t => t.kind === "caisse")
      || round.tickets[0];
}
async function loadRecentTickets() {
  const tickets = await call("/tickets");
  knownTickets = tickets;
  const rounds = ticketRounds(tickets.filter(t => t.order_status === "paid"))
    .sort((a, b) => new Date(b.created_at) - new Date(a.created_at))
    .slice(0, 8);
  /* Round total paid: representative items priced from the order. */
  const totals = {}, ordersById = {};
  await Promise.all(rounds.map(async r => {
    try {
      const order = await call(`/orders/${r.order_id}`);
      ordersById[r.order_id] = order;
      const price = {};
      order.items.forEach(i => price[i.id] = i.price);
      totals[r.key] = billTicket(r).items.reduce(
        (sum, i) => sum + (price[i.order_item_id] || 0) * i.quantity, 0);
    } catch { /* total simply omitted if the order fetch fails */ }
  }));
  const count = $("#recent-count");
  count.textContent = rounds.length;
  count.hidden = !rounds.length;
  $("#recent-tickets").innerHTML = rounds.map(r => {
    const t = billTicket(r);
    return `
    <div class="card ticket">
      <div class="head"><span class="tableno">TABLE N° ${t.table_number}</span>
        <span class="badge neutral">Caisse</span></div>
      <div class="muted small">${zoneLabel(t.zone)} · Serveur : ${esc(t.waiter_name)} ·
        ${timeOf(t.created_at)} · Payé${isPrinted(t) ? " · imprimé" : ""}</div>
      <div class="small">${t.items.map(i =>
        `${i.quantity} × ${esc(i.name)}${i.note ? ` (${esc(i.note)})` : ""}`).join(", ")}</div>
      ${totals[r.key] != null ? `<div class="recent-total">
        <span class="muted small">Total payé</span>
        <strong>${mad(totals[r.key])}</strong></div>` : ""}
      <div class="row" style="margin-top:.55rem">
        <button class="btn small primary" data-print-ticket="${t.id}">${printLabel(t)}</button>
        <button class="btn small" data-download-receipt="${r.order_id}">⬇ Télécharger</button>
        <button class="btn small" data-ticket="${t.id}">Aperçu</button>
      </div>
    </div>`;
  }).join("") || '<p class="muted">Aucun ticket payé pour le moment.</p>';
  $$("#recent-tickets [data-ticket]").forEach(c => c.onclick = async () => {
    const r = await call(`/tickets/${c.dataset.ticket}/text`);
    modalHTML("Ticket", `<pre class="ticket-text">${esc(r.text)}</pre>`);
  });
  $$("#recent-tickets [data-print-ticket]").forEach(b => b.onclick = () =>
    printBillets([+b.dataset.printTicket], b).catch(e => toast(e.message, true)));
  $$("#recent-tickets [data-download-receipt]").forEach(b => b.onclick = async () => {
    try {
      const order = ordersById[+b.dataset.downloadReceipt]
        || await call(`/orders/${b.dataset.downloadReceipt}`);
      downloadReceipt(receiptFromOrder(order, order.payment));
    } catch (e) { toast(e.message, true); }
  });
}
/* Collapse / expand Derniers tickets (chevron), persisted. */
(function initRecentToggle() {
  const btn = $("#recent-toggle"), wrap = $("#recent-tickets-wrap");
  if (!btn || !wrap) return;
  const apply = collapsed => {
    wrap.classList.toggle("collapsed", collapsed);
    btn.setAttribute("aria-expanded", String(!collapsed));
    btn.classList.toggle("collapsed", collapsed);
  };
  apply(localStorage.getItem("recent-tickets-collapsed") === "1");
  btn.onclick = () => {
    const collapsed = !wrap.classList.contains("collapsed");
    apply(collapsed);
    localStorage.setItem("recent-tickets-collapsed", collapsed ? "1" : "0");
  };
})();
$("#refresh-caisse").onclick = async () => {
  const btn = $("#refresh-caisse");
  btn.classList.add("spinning"); btn.disabled = true;
  try {
    await Promise.all([loadCaisse(),
      new Promise(r => setTimeout(r, 450))]);
  } catch (e) { toast(e.message, true); }
  finally { btn.classList.remove("spinning"); btn.disabled = false; }
};
renderOrderEmpty();
$("#refresh-serveur").onclick = async () => {
  const btn = $("#refresh-serveur");
  btn.classList.add("spinning"); btn.disabled = true;
  try {
    await Promise.all([loadServeur(),
      new Promise(r => setTimeout(r, 450))]);
  } catch (e) { toast(e.message, true); }
  finally { btn.classList.remove("spinning"); btn.disabled = false; }
};

/* ---------- Cuisine / Bar ticket queues (KDS) ---------- */
const ICON_PRINTER = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"
  stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
  <path d="M6 9V3h12v6"/><path d="M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2"/>
  <rect x="6" y="14" width="12" height="8" rx="1"/></svg>`;
const ICON_CHECK = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4"
  stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
  <path d="M20 6 9 17l-5-5"/></svg>`;
const ICON_USER = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"
  stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
  <circle cx="12" cy="8" r="3.6"/><path d="M4.5 20.5c.8-3.6 3.8-5.4 7.5-5.4s6.7 1.8 7.5 5.4"/></svg>`;
const kdsLabel = s => ({pending:"En attente", preparing:"En cours",
  ready:"Prêt", served:"Servi"})[s] || statusLabel(s);
const kdsTickets = {cuisine:[], bar:[]};
const kdsFilter = {cuisine:"all", bar:"all"};  // all | pending | preparing
/* Tap-to-strike-off is visual only: struck item keys persist locally. */
let kdsStruck = {};
try { kdsStruck = JSON.parse(localStorage.getItem("kds-struck-items") || "{}"); }
catch { kdsStruck = {}; }
const saveStruck = () =>
  localStorage.setItem("kds-struck-items", JSON.stringify(kdsStruck));
const strikeKey = (kind, t, i, idx) =>
  `${kind}:${t.id}:${i.order_item_id ?? idx}`;

function renderTickets(kind) {
  const tickets = kdsTickets[kind];
  const pending = tickets.filter(t => t.status === "pending").length;
  const preparing = tickets.filter(t => t.status === "preparing").length;
  const ready = tickets.filter(t => t.status === "ready").length;
  $(`#kds-counters-${kind}`).textContent =
    `${pending} en attente · ${preparing} en cours` +
    (ready ? ` · ${ready} prêt${ready > 1 ? "s" : ""}` : "");
  const counts = {all:`Tous (${tickets.length})`,
                  pending:`En attente (${pending})`,
                  preparing:`En cours (${preparing})`};
  $$(`[data-kds-filter][data-station="${kind}"]`).forEach(b => {
    b.textContent = counts[b.dataset.kdsFilter];
    const on = b.dataset.kdsFilter === kdsFilter[kind];
    b.classList.toggle("active", on);
    b.setAttribute("aria-pressed", String(on));
  });
  const shown = tickets
    .filter(t => kdsFilter[kind] === "all" || t.status === kdsFilter[kind])
    .sort((a, b) => new Date(a.created_at) - new Date(b.created_at) || a.id - b.id);
  const grid = $(`#tickets-${kind}`);
  if (!shown.length) {
    const msg = tickets.length
      ? (kdsFilter[kind] === "pending" ? "Aucun ticket en attente."
                                         : "Aucun ticket en cours.")
      : (kind === "bar" ? "Aucun ticket en attente au bar"
                        : "Aucun ticket en attente en cuisine");
    grid.innerHTML = `<div class="kds-empty">
      <span class="kds-empty-icon">${ICON_CHECK}</span><p>${msg}</p></div>`;
    return;
  }
  grid.innerHTML = shown.map(t => {
    const printed = isPrinted(t);
    return `
    <article class="kds-card status-${t.status}">
      <div class="kds-card-head">
        <span class="kds-tableno">TABLE N° ${t.table_number}</span>
        <span class="kds-status ${t.status}">
          <span class="kds-status-dot" aria-hidden="true"></span>${kdsLabel(t.status)}</span>
      </div>
      <div class="kds-meta">
        <span class="kds-zone ${t.zone}">${zoneLabel(t.zone)}</span>
        <span class="kds-meta-item">${ICON_USER}${esc(capName(t.waiter_name))}</span>
        <span class="kds-meta-item">${timeOf(t.created_at)}</span>
        <span class="kds-elapsed">${ICON_CLOCK}<span data-since="${esc(t.created_at)}">${elapsedLabel(t.created_at)}</span></span>
      </div>
      <ul class="kds-items">${t.items.map((i, idx) => {
        const key = strikeKey(kind, t, i, idx);
        const struck = !!kdsStruck[key];
        return `<li><button type="button" class="kds-item${struck ? " struck" : ""}"
            data-strike="${esc(key)}" aria-pressed="${struck}"
            title="Marquer comme préparé">
          <span class="kds-qty">${i.quantity} ×</span>
          <span class="kds-item-main"><span class="kds-item-name">${esc(i.name)}</span>
          ${i.note ? `<span class="kds-note">(${esc(i.note)})</span>` : ""}</span>
        </button></li>`; }).join("")}</ul>
      <div class="kds-actions">
        <button type="button" class="kds-print${printed ? " is-printed" : ""}"
                data-print-ticket="${t.id}"
                title="${printed ? "Réimprimer le ticket" : "Imprimer le ticket"}"
                aria-label="${printed ? "Réimprimer le ticket" : "Imprimer le ticket"}">${ICON_PRINTER}</button>
        ${t.status !== "ready" ? `<button type="button" class="kds-ready"
            data-status="ready" data-id="${t.id}">${ICON_CHECK}<span>Prêt</span></button>` : ""}
        ${t.status === "ready" ? `<button type="button" class="kds-ready"
            data-status="served" data-id="${t.id}">${ICON_CHECK}<span>Servi</span></button>` : ""}
      </div>
    </article>`; }).join("");
  $$(`#tickets-${kind} [data-print-ticket]`).forEach(b => b.onclick = () =>
    printBillets([+b.dataset.printTicket], b).catch(e => toast(e.message, true)));
  $$(`#tickets-${kind} [data-status]`).forEach(b => b.onclick = async () => {
    b.disabled = true;
    try {
      await call(`/tickets/${b.dataset.id}/status`,
        {method:"PATCH", body:{status:b.dataset.status}});
      loadTickets(kind);
    } catch (e) { toast(e.message, true); b.disabled = false; }
  });
  $$(`#tickets-${kind} [data-strike]`).forEach(b => b.onclick = () => {
    const key = b.dataset.strike;
    if (kdsStruck[key]) delete kdsStruck[key]; else kdsStruck[key] = true;
    saveStruck();
    b.classList.toggle("struck", !!kdsStruck[key]);
    b.setAttribute("aria-pressed", String(!!kdsStruck[key]));
  });
}
async function loadTickets(kind) {
  kdsTickets[kind] = (await call(`/tickets?kind=${kind}`))
    .filter(t => t.status !== "served");
  /* Drop strike marks of tickets that left this station queue. */
  const alive = new Set(kdsTickets[kind].map(t => `${kind}:${t.id}:`));
  let pruned = false;
  for (const key of Object.keys(kdsStruck)) {
    if (key.startsWith(`${kind}:`) &&
        ![...alive].some(p => key.startsWith(p))) {
      delete kdsStruck[key]; pruned = true;
    }
  }
  if (pruned) saveStruck();
  renderTickets(kind);
}
$$("[data-kds-filter]").forEach(b => b.onclick = () => {
  kdsFilter[b.dataset.station] = b.dataset.kdsFilter;
  renderTickets(b.dataset.station);
});
$$("[data-refresh]").forEach(b => b.onclick = async () => {
  b.classList.add("spinning"); b.disabled = true;
  try {
    await Promise.all([loadTickets(b.dataset.refresh),
      new Promise(r => setTimeout(r, 450))]);
  } catch (e) { toast(e.message, true); }
  finally { b.classList.remove("spinning"); b.disabled = false; }
});
/* Keep KDS elapsed timers ticking without a refetch. */
setInterval(() => {
  if (currentView !== "cuisine" && currentView !== "bar") return;
  $$(`#tickets-${currentView} [data-since]`).forEach(el =>
    el.textContent = elapsedLabel(el.dataset.since));
}, 30000);

/* ---------- Stock (matières & consommables, pas le menu) ---------- */
let stockItems = [];
let stockQuery = "";
let stockFilter = "all";  // all | normal | low (low = quantité <= seuil bas)
const ICON_MINUS = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"
  stroke-linecap="round" aria-hidden="true"><path d="M5 12h14"/></svg>`;
const ICON_PLUS = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"
  stroke-linecap="round" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>`;
const ICON_PENCIL = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"
  stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
  <path d="M17 3a2.8 2.8 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z"/></svg>`;
const ICON_TRASH = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"
  stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
  <path d="M3 6h18M8 6V4a1 1 0 0 1 1-1h6a1 1 0 0 1 1 1v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/>
  <path d="M10 11v6M14 11v6"/></svg>`;
/* Quantity state: crimson at/below seuil, amber near it, emerald healthy. */
const stockState = i => i.level === "low" ? "low"
  : (i.low_threshold > 0 && i.quantity <= i.low_threshold * 1.5 ? "near" : "ok");
async function loadStock() {
  stockItems = await call("/stock");
  renderStock();
}
function renderStock() {
  const items = stockItems;
  const lowCount = items.filter(i => i.level === "low").length;
  const counts = {all:`Tous (${items.length})`,
                  normal:`Niveau normal (${items.length - lowCount})`,
                  low:null};  // low button keeps its dot; label set below
  $$("#stock-filters button").forEach(b => {
    const f = b.dataset.stockFilter;
    if (f === "low") b.innerHTML =
      `<span class="stock-low-dot" aria-hidden="true"></span>Stock faible (${lowCount})`;
    else b.textContent = counts[f];
    const on = f === stockFilter;
    b.classList.toggle("active", on);
    b.setAttribute("aria-pressed", String(on));
  });
  const q = stockQuery.trim().toLowerCase();
  const shown = items.filter(i =>
    (stockFilter === "all" || (stockFilter === "low") === (i.level === "low")) &&
    (!q || i.name.toLowerCase().includes(q)));
  $("#stock-rows").innerHTML = shown.map(i => {
    const state = stockState(i);
    return `
    <tr>
      <td><span class="stock-name">${esc(i.name)}</span>
        <span class="stock-unit-badge">${esc(i.unit)}</span></td>
      <td><span class="stock-qty ${state}">${i.quantity}</span>
        <span class="stock-unit">${esc(i.unit)}</span>
        ${i.level === "low" ? '<span class="badge low">faible</span>' : ""}</td>
      <td><div class="stock-level"><div class="stock-level-fill ${state}"
        style="width:${Math.min(100, Math.max(4, i.level_ratio / 3 * 100))}%"></div></div></td>
      <td><span class="stock-threshold">${i.low_threshold}</span></td>
      <td><div class="stock-actions">
        <span class="stock-stepper">
          <button type="button" data-adjust="${i.id}" data-delta="-1"
                  title="Retirer 1" aria-label="Retirer 1 ${esc(i.name)}">${ICON_MINUS}</button>
          <button type="button" data-adjust="${i.id}" data-delta="1"
                  title="Ajouter 1" aria-label="Ajouter 1 ${esc(i.name)}">${ICON_PLUS}</button>
        </span>
        <button type="button" class="stock-adjust" data-adjust-custom="${i.id}">Ajuster</button>
        <button type="button" class="stock-icon-btn" data-stock-edit="${i.id}"
                title="Modifier" aria-label="Modifier ${esc(i.name)}">${ICON_PENCIL}</button>
        <button type="button" class="stock-icon-btn danger" data-stock-del="${i.id}"
                title="Supprimer" aria-label="Supprimer ${esc(i.name)}">${ICON_TRASH}</button>
      </div></td>
    </tr>`;
  }).join("") ||
    `<tr><td colspan="5" class="empty">${items.length
      ? "Aucun article dans ce filtre."
      : "Stock vide — ajoutez café, Kleenex, eau…"}</td></tr>`;
  const adjust = async (id, delta, reason) => {
    await call(`/stock/${id}/adjust`, {method:"POST", body:{delta, reason}});
    loadStock();
  };
  $$("[data-adjust]").forEach(b => b.onclick = () =>
    adjust(b.dataset.adjust, +b.dataset.delta).catch(e => toast(e.message, true)));
  $$("[data-adjust-custom]").forEach(b => b.onclick = async () => {
    const v = await modalForm("Ajuster le stock", [
      {name:"delta", label:"Quantité (+ entrée / − sortie)", type:"number", step:"any", required:true},
      {name:"reason", label:"Raison (achat, perte, inventaire…)"}], "Ajuster");
    if (v) adjust(b.dataset.adjustCustom, v.delta, v.reason || null)
      .catch(e => toast(e.message, true));
  });
  $$("[data-stock-edit]").forEach(b => b.onclick = () =>
    stockForm(items.find(i => i.id == b.dataset.stockEdit)));
  $$("[data-stock-del]").forEach(b => b.onclick = async () => {
    if (!(await confirmAction("Supprimer cet article de stock ?"))) return;
    try { await call(`/stock/${b.dataset.stockDel}`, {method:"DELETE"}); loadStock(); }
    catch (e) { toast(e.message, true); }
  });
}
async function stockForm(item=null) {
  const v = await modalForm(item ? "Modifier l'article" : "Ajouter au stock", [
    {name:"name", label:"Article (café, Kleenex, papier hygiénique, eau 33cl…)",
     value:item?.name, required:true},
    {name:"unit", label:"Unité (kg, L, boîte, bouteille…)", value:item?.unit || "unité", required:true},
    {name:"quantity", label:"Quantité restante", type:"number", step:"any", min:0,
     value:item?.quantity ?? 0, required:true},
    {name:"low_threshold", label:"Seuil bas (rouge en dessous)", type:"number", step:"any", min:0,
     value:item?.low_threshold ?? 0, required:true},
  ], item ? "Enregistrer" : "Ajouter");
  if (!v) return;
  try {
    if (item) await call(`/stock/${item.id}`, {method:"PATCH", body:v});
    else await call("/stock", {method:"POST", body:v});
    toast("Stock mis à jour"); loadStock();
  } catch (e) { toast(e.message, true); }
}
$("#stock-add").onclick = () => stockForm();
$("#stock-search").oninput = e => { stockQuery = e.target.value; renderStock(); };
$$("#stock-filters button").forEach(b => b.onclick = () => {
  stockFilter = b.dataset.stockFilter;
  renderStock();
});

/* ---------- Rapports ---------- */
const REPORT_ICONS = {
  wallet: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 7.5A2.5 2.5 0 0 1 5.5 5h12A2.5 2.5 0 0 1 20 7.5v9A2.5 2.5 0 0 1 17.5 19h-12A2.5 2.5 0 0 1 3 16.5Z"/><path d="M3 7.5h14.5a2.5 2.5 0 0 1 0 5H3"/><circle cx="16.5" cy="14.5" r=".6" fill="currentColor"/></svg>',
  receipt: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 3h14v18l-2.3-1.6L14.4 21l-2.4-1.6L9.6 21l-2.3-1.6L5 21Z"/><path d="M9 8h6M9 12h6"/></svg>',
  tag: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12.6 3.5H20v7.4L11 19.9a2 2 0 0 1-2.8 0L4.1 15.8a2 2 0 0 1 0-2.8Z"/><circle cx="16" cy="7.5" r="1.3"/></svg>',
  card: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="2.5" y="5" width="19" height="14" rx="2.5"/><path d="M2.5 10h19M6 15h4"/></svg>',
  check: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8.5 12.2 2.4 2.4 4.6-5"/></svg>',
};
let reportDays = 1;
const localISODate = (d = new Date()) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

function reportTrend(current, previous, compareLabel, invert = false) {
  if (!previous) return "";
  const pct = Math.round((current - previous) / previous * 100);
  const good = invert ? pct < 0 : pct > 0;
  const cls = pct === 0 ? "flat" : good ? "up" : "down";
  const sign = pct > 0 ? "+" : "";
  return `<span class="report-trend ${cls}">${sign}${pct}% ${compareLabel}</span>`;
}

function reportSeriesChart(series, granularity) {
  if (!series.length || !series.some(s => s.revenue > 0))
    return `<div class="report-empty">Aucune vente sur la période.</div>`;
  const W = 720, H = 262, L = 46, R = 14, T = 16, B = 36;
  const iw = W - L - R, ih = H - T - B;
  const maxRaw = Math.max(...series.map(s => s.revenue));
  const step = Math.pow(10, Math.floor(Math.log10(maxRaw || 1)));
  const max = Math.max(step, Math.ceil(maxRaw / step) * step);
  const slot = iw / series.length;
  const barW = Math.min(34, Math.max(5, slot * 0.58));
  const x = i => L + slot * i + slot / 2;
  const y = v => T + ih - (v / max) * ih;
  const points = series.map((s, i) => [x(i), y(s.revenue)]);
  const line = points.map((p, i) => `${i ? "L" : "M"}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(" ");
  const area = `${line} L${x(series.length - 1).toFixed(1)},${T + ih} L${x(0).toFixed(1)},${T + ih} Z`;
  const grid = [0, .25, .5, .75, 1].map(f => `
    <line x1="${L}" x2="${W - R}" y1="${y(max * f)}" y2="${y(max * f)}" class="report-gridline"/>
    <text x="${L - 8}" y="${y(max * f) + 4}" text-anchor="end" class="report-axis">${Math.round(max * f)}</text>`).join("");
  const showLabel = i => granularity === "hour" ? i % 2 === 0
    : series.length <= 7 || i % 5 === 0 || i === series.length - 1;
  const bars = series.map((s, i) => `
    <g class="report-bar-hit" data-label="${esc(s.label)}" data-revenue="${s.revenue}"
       data-orders="${s.orders}">
      <rect x="${L + slot * i}" y="${T}" width="${slot}" height="${ih}" fill="transparent"/>
      <rect class="report-chart-bar" x="${(x(i) - barW / 2).toFixed(1)}"
        y="${y(s.revenue).toFixed(1)}" width="${barW.toFixed(1)}"
        height="${Math.max(0, T + ih - y(s.revenue)).toFixed(1)}" rx="4"/>
      <circle class="report-chart-dot" cx="${x(i).toFixed(1)}" cy="${y(s.revenue).toFixed(1)}" r="3.2"/>
      ${showLabel(i) ? `<text x="${x(i).toFixed(1)}" y="${H - 12}" text-anchor="middle"
        class="report-axis">${esc(s.label)}</text>` : ""}
    </g>`).join("");
  return `<div class="report-chart-wrap">
    <svg class="report-chart" viewBox="0 0 ${W} ${H}" role="img"
         aria-label="Évolution des ventes">
      <defs><linearGradient id="report-area-grad" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0%" class="report-grad-top"/><stop offset="100%" class="report-grad-bottom"/>
      </linearGradient></defs>
      ${grid}<path d="${area}" fill="url(#report-area-grad)"/>
      <path d="${line}" class="report-chart-line"/>${bars}
    </svg><div class="report-tooltip" hidden></div></div>`;
}

function reportDonut(categories, total) {
  if (!categories.length || !total)
    return `<div class="report-empty">Aucune vente sur la période.</div>`;
  const colors = ["#0F3D2E", "#C88A3B", "#52525B", "#10B981", "#D99B4E", "#8A8F98"];
  const radius = 68, circ = 2 * Math.PI * radius;
  let offset = 0;
  const segments = categories.map((c, i) => {
    const frac = c.revenue / total;
    const seg = `<circle cx="90" cy="90" r="${radius}" fill="none"
      stroke="${colors[i % colors.length]}" stroke-width="27" stroke-linecap="round"
      stroke-dasharray="${Math.max(0, frac * circ - 3).toFixed(1)} ${circ.toFixed(1)}"
      stroke-dashoffset="${(-offset * circ).toFixed(1)}"
      transform="rotate(-90 90 90)"><title>${esc(c.name)} : ${mad(c.revenue)}</title></circle>`;
    offset += frac;
    return seg;
  }).join("");
  const legend = categories.map((c, i) => `
    <div class="report-legend-row">
      <span class="dot" style="background:${colors[i % colors.length]}"></span>
      <span class="report-legend-name">${esc(c.name)}</span>
      <span class="report-pct">${Math.round(c.revenue / total * 100)}%</span>
      <strong>${mad(c.revenue)}</strong></div>`).join("");
  return `<div class="report-donut-wrap">
    <svg class="report-donut" viewBox="0 0 180 180" role="img"
         aria-label="Répartition par catégorie">${segments}
      <text x="90" y="88" text-anchor="middle" class="report-donut-total">${mad(total)}</text>
      <text x="90" y="108" text-anchor="middle" class="report-donut-label">Recette</text>
    </svg><div class="report-legend">${legend}</div></div>`;
}

async function loadReport() {
  const btn = $("#report-load");
  btn.disabled = true;
  try {
    if (!$("#report-day").value) $("#report-day").value = localISODate();
    const day = $("#report-day").value;
    const r = await call(`/reports/daily?day=${day}&days=${reportDays}`);
    const days = r.period ? r.period.days : reportDays;
    const fmtDay = iso => capName(new Date(iso + "T12:00:00").toLocaleDateString(
      "fr-FR", {day: "numeric", month: "long", year: "numeric"}));
    $("#report-date-label").textContent = days === 1
      ? fmtDay(r.date)
      : `${fmtDay(r.period.start)} → ${fmtDay(r.period.end)}`;
    const compareLabel = days === 1 ? "vs hier" : "vs période précédente";
    const prev = r.previous || {};
    const avg = r.orders_paid ? r.revenue / r.orders_paid : 0;
    const cash = r.by_method.cash || 0, card = r.by_method.card || 0;
    const payTotal = cash + card;
    const cashPct = payTotal ? Math.round(cash / payTotal * 100) : 0;
    const cardPct = payTotal ? 100 - cashPct : 0;
    const waiters = Object.entries(r.per_waiter)
      .sort((a, b) => b[1].revenue - a[1].revenue);
    const topQty = r.top_products.length ? r.top_products[0].quantity : 0;
    const categories = r.categories || [];
    const catTotal = categories.reduce((sum, c) => sum + c.revenue, 0);
    const revenueBadge = reportTrend(r.revenue, prev.revenue, compareLabel)
      || `<span class="report-trend flat">Ticket moyen : ${mad(avg)}</span>`;
    const kpi = (icon, tone, label, value, foot = "") => `
      <div class="report-kpi">
        <div class="report-kpi-top"><div class="report-kpi-label">${label}</div>
          <span class="report-kpi-icon ${tone}">${icon}</span></div>
        <div class="report-kpi-value">${value}</div>
        <div class="report-kpi-foot">${foot}</div></div>`;
    const empty = msg => `<div class="report-empty">${msg}</div>`;
    const revenueLabel = days === 1 ? "Recette du jour"
      : `Recette · ${days} jours`;
    $("#report-body").innerHTML = `
    <div class="report-kpis">
      ${kpi(REPORT_ICONS.wallet, "emerald", revenueLabel, mad(r.revenue), revenueBadge)}
      ${kpi(REPORT_ICONS.receipt, "gold", "Commandes payées", r.orders_paid,
        reportTrend(r.orders_paid, prev.orders_paid, compareLabel)
        || `<span class="report-trend flat">Ticket moyen : ${mad(avg)}</span>`)}
      ${kpi(REPORT_ICONS.tag, "gold", "Remises", mad(r.discounts),
        reportTrend(r.discounts, prev.discounts, compareLabel, true))}
      <div class="report-kpi">
        <div class="report-kpi-top"><div class="report-kpi-label">Espèces / Carte</div>
          <span class="report-kpi-icon emerald">${REPORT_ICONS.card}</span></div>
        <div class="report-kpi-value">${mad(cash)} / ${mad(card)}</div>
        <div class="report-kpi-foot">
          <div class="report-pay-bar" role="img"
               aria-label="Espèces ${cashPct}%, carte ${cardPct}%">
            <span class="cash" style="width:${cashPct}%"></span>
            <span class="card" style="width:${cardPct}%"></span></div>
          <div class="report-pay-legend"><span>Espèces ${cashPct}%</span>
            <span>Carte ${cardPct}%</span></div>
        </div></div>
    </div>
    <div class="report-charts">
      <div class="report-card report-chart-card">
        <h3>${r.series_granularity === "day"
          ? "Évolution des ventes par jour" : "Évolution des ventes par heure"}</h3>
        ${reportSeriesChart(r.series || [], r.series_granularity)}
      </div>
      <div class="report-card"><h3>Répartition par catégorie</h3>
        ${reportDonut(categories, catTotal)}
      </div>
    </div>
    <div class="report-grid">
      <div class="report-card"><h3>Par serveur</h3>
        ${waiters.length ? waiters.map(([name, s]) => {
          const share = r.revenue ? Math.round(s.revenue / r.revenue * 100) : 0;
          return `
          <div class="report-row">
            <span class="report-avatar">${esc(capName(name).slice(0, 1))}</span>
            <div class="report-row-main">
              <div class="report-row-top"><strong>${esc(capName(name))}</strong>
                <span class="report-cmd-pill">${s.orders} cmd</span>
                <span>${mad(s.revenue)}</span></div>
              <div class="report-bar"><span style="width:${share}%"></span></div>
              <div class="report-row-sub">${share}% de la recette</div>
            </div></div>`;
        }).join("")
        : empty("Aucune vente sur la période.")}
      </div>
      <div class="report-card"><h3>Top produits</h3>
        ${r.top_products.length ? r.top_products.map((p, i) => `
          <div class="report-row">
            <span class="report-rank">${i + 1}</span>
            <div class="report-row-main">
              <div class="report-row-top"><strong>${esc(p.name)}</strong>
                <span class="report-qty-pill">× ${p.quantity}</span>
                <span>${p.revenue != null ? mad(p.revenue) : ""}</span></div>
              <div class="report-bar gold"><span style="width:${topQty ? Math.round(p.quantity / topQty * 100) : 0}%"></span></div>
            </div></div>`).join("")
        : empty("Aucune vente sur la période.")}
      </div>
      <div class="report-card"><h3>Stock faible</h3>
        ${r.low_stock.length ? `<div class="report-low-list">${r.low_stock.map(i => `
          <span class="report-low-pill"><span class="dot"></span>${esc(i.name)}
            <strong>${i.quantity} ${esc(i.unit)}</strong></span>`).join("")}</div>`
        : `<div class="report-stock-ok"><span class="report-stock-ok-icon">
            ${REPORT_ICONS.check}</span>
            <span>Tous les niveaux de stock sont optimaux</span></div>`}
      </div>
    </div>`;
    const tooltip = $(".report-tooltip", $("#report-body"));
    if (tooltip) $$(".report-bar-hit", $("#report-body")).forEach(hit => {
      hit.addEventListener("mouseenter", () => {
        tooltip.textContent =
          `${hit.dataset.label} · ${mad(Number(hit.dataset.revenue))} · ` +
          `${hit.dataset.orders} commande${hit.dataset.orders > 1 ? "s" : ""}`;
        tooltip.hidden = false;
      });
      hit.addEventListener("mousemove", e => {
        const wrap = tooltip.parentElement.getBoundingClientRect();
        tooltip.style.left = `${e.clientX - wrap.left}px`;
        tooltip.style.top = `${e.clientY - wrap.top}px`;
      });
      hit.addEventListener("mouseleave", () => { tooltip.hidden = true; });
    });
    loadClosureHistory().catch(() => {});
  } finally { btn.disabled = false; }
}
function paintReportPeriods() {
  $$("[data-report-days]").forEach(b =>
    b.classList.toggle("active", Number(b.dataset.reportDays) === reportDays));
}
$$("[data-report-days]").forEach(b => b.onclick = () => {
  reportDays = Number(b.dataset.reportDays);
  if (reportDays === 1) $("#report-day").value = localISODate();
  paintReportPeriods();
  loadReport().catch(e => toast(e.message, true));
});
$("#report-load").onclick = () => loadReport().catch(e => toast(e.message, true));

/* ---------- Clôture de caisse (rapport Z, fin de journée) ---------- */
async function loadClosureHistory() {
  const rows = await call("/closures");
  const el = $("#closure-history");
  if (!el) return;
  const when = iso => new Date(iso).toLocaleString("fr-FR",
    {day: "2-digit", month: "2-digit", year: "numeric",
     hour: "2-digit", minute: "2-digit"});
  el.innerHTML = `
  <div class="report-card closure-history-card">
    <h3>Clôtures de caisse (rapports Z)</h3>
    ${rows.length ? rows.map(c => `
      <div class="closure-history-row">
        <div class="closure-history-main">
          <strong>${when(c.closed_at)}</strong>
          <span class="muted small">CA ${mad(c.revenue)} ·
            ${c.orders_paid} commande${c.orders_paid > 1 ? "s" : ""} ·
            Espèces ${mad(c.cash_total)} · Carte ${mad(c.card_total)}</span>
        </div>
        <span class="closure-ecart ${Math.abs(c.difference) < 0.005 ? "ok" : "bad"}">
          Écart ${c.difference > 0 ? "+" : ""}${mad(c.difference)}</span>
      </div>`).join("")
    : `<div class="report-empty">Aucune clôture pour le moment. ` +
      `En fin de journée, cliquez « Clôture de caisse ».</div>`}
  </div>`;
}

async function openClosure() {
  const p = await call("/closures/today");
  const overlay = $("#overlay"), box = $("#modal-box");
  const row = (label, value, cls = "") =>
    `<div class="closure-row ${cls}"><span>${label}</span><strong>${value}</strong></div>`;
  box.innerHTML = `
    <h2>Clôture de caisse — rapport Z</h2>
    <p class="muted small">Journée du ${esc(p.business_date)} · comptez les
      espèces dans le tiroir, puis confirmez. Le rapport Z s'imprime sur
      l'imprimante caisse.</p>
    ${p.open_orders ? `<p class="closure-warning">⚠ ${p.open_orders}
      commande${p.open_orders > 1 ? "s" : ""} non payée${p.open_orders > 1 ? "s" : ""}
      (${mad(p.open_orders_total)}) — elles ne sont pas dans les totaux.</p>` : ""}
    <div class="closure-totals">
      ${row("Chiffre d'affaires", mad(p.revenue))}
      ${row("Commandes payées", p.orders_paid)}
      ${row("Espèces encaissées", mad(p.cash_total))}
      ${row("Carte", mad(p.card_total))}
      ${row("Remises", mad(p.discounts))}
      ${row("Ticket moyen", mad(p.average_ticket))}
    </div>
    <form id="closure-form">
      <label>Fond de caisse (DH)</label>
      <input name="opening_float" type="number" min="0" step="0.5"
             inputmode="decimal" value="0" required>
      <label>Espèces comptées dans le tiroir (DH)</label>
      <input name="counted_cash" type="number" min="0" step="0.5"
             inputmode="decimal" placeholder="Ex. 1250" required>
      <div class="closure-totals closure-check">
        ${row("Espèces attendues (fond + espèces)",
              `<span id="closure-expected">${mad(p.cash_total)}</span>`)}
        <div class="closure-row"><span>Écart</span>
          <strong id="closure-diff" class="closure-diff">—</strong></div>
      </div>
      <p class="closure-warning" id="closure-duplicate" ${p.already_closed_today ? "" : "hidden"}>
        ⚠ La caisse a déjà été clôturée aujourd'hui
        (${p.already_closed_today} fois). Une nouvelle clôture sera enregistrée.
        <label class="closure-confirm"><input type="checkbox" id="closure-confirm">
          Je confirme une nouvelle clôture</label></p>
      <div class="actions">
        <button type="button" class="btn" id="closure-cancel">Annuler</button>
        <button type="submit" class="btn primary" id="closure-submit">Clôturer</button>
      </div>
    </form>`;
  overlay.classList.add("open");
  box.classList.add("closure-modal");
  const form = $("#closure-form", box);
  const fond = form.elements.opening_float;
  const counted = form.elements.counted_cash;
  const confirmBox = $("#closure-confirm", box);
  const submit = $("#closure-submit", box);
  const paint = () => {
    const expected = (Number(fond.value) || 0) + p.cash_total;
    $("#closure-expected", box).textContent = mad(expected);
    const diffEl = $("#closure-diff", box);
    if (counted.value === "") {
      diffEl.textContent = "—";
      diffEl.className = "closure-diff";
    } else {
      const diff = Math.round((Number(counted.value) - expected) * 100) / 100;
      diffEl.textContent = `${diff > 0 ? "+" : ""}${mad(diff)}`;
      diffEl.className = `closure-diff ${Math.abs(diff) < 0.005 ? "ok" : "bad"}`;
    }
    submit.disabled = p.already_closed_today > 0 && !confirmBox.checked;
  };
  fond.oninput = counted.oninput = paint;
  if (confirmBox) confirmBox.onchange = paint;
  paint();
  counted.focus();
  const close = () => {
    overlay.classList.remove("open");
    box.classList.remove("closure-modal");
    document.removeEventListener("keydown", onKey);
  };
  const onKey = e => { if (e.key === "Escape") close(); };
  document.addEventListener("keydown", onKey);
  $("#closure-cancel", box).onclick = close;
  form.onsubmit = async e => {
    e.preventDefault();
    submit.disabled = true;
    try {
      const c = await call("/closures", {method: "POST", body: {
        opening_float: Number(fond.value) || 0,
        counted_cash: Number(counted.value) || 0,
        confirm_duplicate: !!confirmBox?.checked,
      }});
      close();
      toast(`Clôture enregistrée · écart ${
        c.difference > 0 ? "+" : ""}${mad(c.difference)}`);
      loadReport().catch(() => {});
    } catch (err) {
      if (err.status === 409) {
        /* Someone closed meanwhile: show the duplicate warning. */
        p.already_closed_today = Math.max(1, p.already_closed_today);
        $("#closure-duplicate", box).hidden = false;
        paint();
      }
      toast(err.message, true);
      submit.disabled = false;
      paint();
    }
  };
}
$("#closure-open").onclick = () =>
  openClosure().catch(e => toast(e.message, true));
$("#report-day").onchange = () => {
  reportDays = 1;
  $$("[data-report-days]").forEach(b => b.classList.toggle("active",
    Number(b.dataset.reportDays) === 1 &&
    $("#report-day").value === localISODate()));
  loadReport().catch(e => toast(e.message, true));
};

/* ---------- Réglages ---------- */
const SET_ICONS = {
  qr: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><path d="M14 14h3v3h-3zM21 14v.01M14 21v.01M18 18h3v3h-3z"/></svg>',
  eye: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2.5 12S6 5 12 5s9.5 7 9.5 7-3.5 7-9.5 7-9.5-7-9.5-7Z"/><circle cx="12" cy="12" r="3"/></svg>',
  eyeOff: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 4l16 16"/><path d="M9.9 5.2A9.6 9.6 0 0 1 12 5c6 0 9.5 7 9.5 7a17.6 17.6 0 0 1-3 3.9M6 8A16.9 16.9 0 0 0 2.5 12S6 19 12 19c1.5 0 2.9-.4 4.1-1"/></svg>',
  key: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="8" cy="15.5" r="4.5"/><path d="m11.2 12.3 8.3-8.3M16 7.5l3 3M13.5 10l2.5 2.5"/></svg>',
  pencil: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M16.9 4.1a2.1 2.1 0 0 1 3 3L8 19l-4.2 1.2L5 16Z"/></svg>',
  trash: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 6.5h16M9.5 6V4.5A1.5 1.5 0 0 1 11 3h2a1.5 1.5 0 0 1 1.5 1.5V6M6.5 6.5l1 13A1.5 1.5 0 0 0 9 21h6a1.5 1.5 0 0 0 1.5-1.5l1-13M10 11v6M14 11v6"/></svg>',
  wine: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 3h12v5a6 6 0 0 1-12 0Z"/><path d="M12 14v7M8.5 21h7"/></svg>',
  chef: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 13.5A4.5 4.5 0 1 1 8.6 4.7a5.5 5.5 0 0 1 6.8 0A4.5 4.5 0 1 1 17 13.5V20H7Z"/><path d="M7 16.5h10"/></svg>',
  store: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 10.5 5.5 4h13L20 10.5a3.2 3.2 0 0 1-6.4 0 3.2 3.2 0 0 1-6.4 0 3.2 3.2 0 0 1-3.2 0Z"/><path d="M5.5 13.5V20h13v-6.5M9.5 20v-4h5v4"/></svg>',
  users: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="9" cy="8.5" r="3.5"/><path d="M2.8 20a6.2 6.2 0 0 1 12.4 0M16 5.6a3.5 3.5 0 0 1 0 5.8M17.8 14.2A6.2 6.2 0 0 1 21.2 20"/></svg>',
};
const reglagesData = {waiters: [], menu: [], tables: []};
let menuFilter = "tout", menuQuery = "", regTableFilter = "toutes";

$$("[data-reg-tab]").forEach(b => b.onclick = () => {
  $$("[data-reg-tab]").forEach(x =>
    x.classList.toggle("active", x === b));
  $$("[data-reg-panel]").forEach(p =>
    p.hidden = p.dataset.regPanel !== b.dataset.regTab);
});
$$("[data-menu-filter]").forEach(b => b.onclick = () => {
  menuFilter = b.dataset.menuFilter;
  $$("[data-menu-filter]").forEach(x =>
    x.classList.toggle("active", x === b));
  renderMenu();
});
$("#menu-search").oninput = e => { menuQuery = e.target.value; renderMenu(); };
$$("[data-table-filter]").forEach(b => b.onclick = () => {
  regTableFilter = b.dataset.regTableFilter;
  $$("[data-table-filter]").forEach(x =>
    x.classList.toggle("active", x === b));
  renderTablesSettings();
});

async function loadReglages() {
  const [waiters, menu, tables, printers, backup] = await Promise.all([
    api("/waiters"), call("/menu"), call("/tables"),
    call("/printers/settings"),
    call("/system/backup").catch(() => null)]);
  reglagesData.waiters = waiters;
  reglagesData.menu = menu;
  reglagesData.tables = tables;
  renderWaiters(); renderMenu(); renderTablesSettings();
  renderPrinters(printers);
  renderBackup(backup);
}

/* ---------- Réglages : sauvegarde automatique ---------- */
function renderBackup(status) {
  const pill = $("#backup-state"), line = $("#backup-status");
  if (!pill || !line) return;
  if (!status) {
    pill.textContent = "Indisponible";
    line.textContent = "État de la sauvegarde indisponible.";
    return;
  }
  pill.textContent = status.today_done
    ? "Aujourd'hui ✓" : "En attente";
  pill.className = `backup-state-pill ${status.today_done ? "ok" : "warn"}`;
  if (status.last_backup) {
    const when = new Date(status.last_backup_at).toLocaleString("fr-FR",
      {day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit"});
    const kb = Math.max(1, Math.round(status.last_backup_size / 1024));
    line.textContent = `Dernière sauvegarde : ${status.last_backup} ` +
      `(${when}, ${kb} Ko) · ${status.count}/${status.keep} conservées`;
  } else {
    line.textContent = "Aucune sauvegarde pour le moment.";
  }
}
$("#backup-now").onclick = async e => {
  e.currentTarget.disabled = true;
  try {
    renderBackup(await call("/system/backup", {method: "POST"}));
    toast("Sauvegarde effectuée");
  } catch (err) { toast(err.message, true); }
  finally { e.currentTarget.disabled = false; }
};

/* ---------- Réglages : imprimantes (caisse / cuisine) ---------- */
function printerCard(which) {
  return $(`[data-printer="${which}"]`);
}
function printerAutoEnabled() {
  return $("#printer-auto").getAttribute("aria-checked") === "true";
}
function setPrinterAuto(on) {
  $("#printer-auto").setAttribute("aria-checked", on ? "true" : "false");
}
function setPrinterStatus(card, text, kind) {
  const pill = $("[data-printer-status]", card);
  $("[data-printer-status-text]", card).textContent = text;
  pill.className = `printer-status-pill${kind ? " " + kind : ""}`;
}
function syncPrinterCard(card) {
  const type = $("[data-printer-type]", card).value;
  const target = $("[data-printer-target]", card).value.trim();
  $("[data-printer-target-label]", card).textContent =
    type === "network" ? "Adresse IP / nom d'hôte"
    : type === "windows" ? "Nom de l'imprimante Windows"
    : "Nom / adresse IP";
  $("[data-printer-target]", card).disabled = !type;
  $("[data-printer-port]", card).disabled = type !== "network";
  $("[data-printer-port-wrap]", card).classList.toggle(
    "is-disabled", type !== "network");
  if (!type) setPrinterStatus(card, "Non configurée", "");
  else if (!target) setPrinterStatus(card, "À compléter", "warn");
  else setPrinterStatus(card, "Configurée", "ok");
}
function updatePrintersState() {
  const configured = ["caisse", "cuisine"].filter(which => {
    const card = printerCard(which);
    return $("[data-printer-type]", card).value &&
      $("[data-printer-target]", card).value.trim();
  }).length;
  const pill = $("#printers-state");
  if (!printerAutoEnabled()) {
    pill.textContent = `Auto désactivée · ${configured}/2 configurées`;
    pill.className = "printers-state-pill is-off";
  } else if (configured === 2) {
    pill.textContent = "Auto · 2/2 actives";
    pill.className = "printers-state-pill is-full";
  } else if (configured === 1) {
    pill.textContent = "Auto · 1/2 configurée";
    pill.className = "printers-state-pill is-partial";
  } else {
    pill.textContent = "Auto · 0/2 configurées";
    pill.className = "printers-state-pill is-none";
  }
}
function renderPrinters(settings) {
  setPrinterAuto(!!settings.auto_print_enabled);
  for (const which of ["caisse", "cuisine"]) {
    const card = printerCard(which), cfg = settings[which] || {};
    $("[data-printer-type]", card).value = cfg.type || "";
    $("[data-printer-target]", card).value = cfg.target || "";
    $("[data-printer-port]", card).value = cfg.port || 9100;
    const feedback = $("[data-printer-feedback]", card);
    feedback.textContent = "";
    feedback.className = "printer-feedback";
    syncPrinterCard(card);
  }
  updatePrintersState();
}
function readPrintersForm() {
  const read = which => {
    const card = printerCard(which);
    const type = $("[data-printer-type]", card).value || null;
    return {
      type,
      target: type ? $("[data-printer-target]", card).value.trim() || null : null,
      port: Number($("[data-printer-port]", card).value) || 9100,
    };
  };
  return {
    auto_print_enabled: printerAutoEnabled(),
    caisse: read("caisse"),
    cuisine: read("cuisine"),
  };
}
async function savePrinters() {
  const body = readPrintersForm();
  for (const which of ["caisse", "cuisine"]) {
    if (body[which].type && !body[which].target)
      throw new Error(
        `Imprimante ${which} : nom ou adresse IP requis`);
  }
  const settings = await call("/printers/settings",
    {method: "PUT", body});
  renderPrinters(settings);
  return settings;
}
$("#printer-auto").onclick = () => {
  setPrinterAuto(!printerAutoEnabled());
  updatePrintersState();
};
$$("[data-printer]").forEach(card => {
  $("[data-printer-type]", card).onchange = () => {
    syncPrinterCard(card); updatePrintersState();
  };
  $("[data-printer-target]", card).oninput = () => {
    syncPrinterCard(card); updatePrintersState();
  };
  $("[data-printer-test]", card).onclick = async e => {
    const which = card.dataset.printer;
    const btn = e.currentTarget;
    const feedback = $("[data-printer-feedback]", card);
    btn.disabled = true;
    btn.classList.add("loading");
    feedback.textContent = "Ticket test envoyé…";
    feedback.className = "printer-feedback muted";
    try {
      await savePrinters();  // test what is on screen, not stale settings
      feedback.textContent = "Ticket test envoyé…";
      feedback.className = "printer-feedback muted";
      await call(`/printers/${which}/test`, {method: "POST"});
      feedback.textContent = "Test imprimé ✓";
      feedback.className = "printer-feedback ok";
      setPrinterStatus(card, "Test OK", "ok");
      toast(`Test imprimé sur l'imprimante ${which}`);
    } catch (err) {
      feedback.textContent = err.message;
      feedback.className = "printer-feedback error";
      syncPrinterCard(card);
      toast(err.message, true);
    } finally {
      btn.disabled = false;
      btn.classList.remove("loading");
    }
  };
});
$("#printers-save").onclick = async e => {
  e.currentTarget.disabled = true;
  try {
    await savePrinters();
    toast("Imprimantes enregistrées");
  } catch (err) { toast(err.message, true); }
  finally { e.currentTarget.disabled = false; }
};
function renderWaiters() {
  const waiters = reglagesData.waiters;
  $("#waiters-count").textContent =
    `${waiters.length} compte${waiters.length > 1 ? "s" : ""}`;
  $("#waiters-list").innerHTML = waiters.map(w => `
    <div class="reglages-row">
      <span class="reglages-avatar">${esc(capName(w.name).slice(0, 1))}</span>
      <div class="reglages-row-main">
        <div class="reglages-row-top">
          <strong>${esc(capName(w.name))}</strong>
          ${w.active ? "" : '<span class="badge low">inactif</span>'}
          <span class="reglages-payday ${w.pay_day ? "" : "muted"}">${
            w.pay_day ? `Paie : le ${w.pay_day} du mois` : "Paie non définie"}</span>
        </div>
        <div class="reglages-pwd-row">
          <span class="reglages-pwd-pill ${w.has_password ? "" : "muted"}">
            <span data-pwd-text="${w.id}">${
              w.has_password ? "••••••" : "Mot de passe non défini"}</span>
            <button type="button" class="reglages-eye" data-w-view="${w.id}"
              title="Voir le mot de passe" aria-label="Voir le mot de passe"
              ${w.has_password ? "" : "disabled"}>${SET_ICONS.eye}</button>
          </span>
        </div>
      </div>
      <div class="reglages-actions">
        <button type="button" class="reglages-icon-btn" data-w-pwd="${w.id}"
          title="Changer le mot de passe" aria-label="Changer le mot de passe">${SET_ICONS.key}</button>
        <button type="button" class="reglages-icon-btn" data-w-edit="${w.id}"
          title="Modifier" aria-label="Modifier">${SET_ICONS.pencil}</button>
        <button type="button" class="reglages-icon-btn danger" data-w-del="${w.id}"
          title="Supprimer" aria-label="Supprimer">${SET_ICONS.trash}</button>
      </div>
    </div>`).join("") || '<p class="muted">Aucun serveur.</p>';
  const codeHeaders = async () => {
    const code = await askCashierCode("Code caissier (mot de passe serveur)");
    return code ? {"X-Cashier-Code": code} : null;
  };
  $$("[data-w-view]").forEach(b => b.onclick = async () => {
    const text = $(`[data-pwd-text="${b.dataset.wView}"]`);
    if (b.dataset.shown) {
      text.textContent = "••••••";
      b.innerHTML = SET_ICONS.eye;
      delete b.dataset.shown;
      return;
    }
    const headers = await codeHeaders(); if (!headers) return;
    try {
      const r = await call(`/waiters/${b.dataset.wView}/password`, {headers});
      text.textContent = r.password ?? "non défini";
      b.innerHTML = SET_ICONS.eyeOff;
      b.dataset.shown = "1";
    } catch (e) { toast(e.message, true); }
  });
  $$("[data-w-pwd]").forEach(b => b.onclick = async () => {
    const v = await modalForm("Changer le mot de passe", [
      {name:"password", label:"Nouveau mot de passe", type:"password", required:true}], "Changer");
    if (!v) return;
    const headers = await codeHeaders(); if (!headers) return;
    try {
      await call(`/waiters/${b.dataset.wPwd}/password`,
        {method:"PUT", body:{password:v.password}, headers});
      toast("Mot de passe changé"); loadReglages();
    } catch (e) { toast(e.message, true); }
  });
  $$("[data-w-edit]").forEach(b => b.onclick = () =>
    waiterForm(waiters.find(w => w.id == b.dataset.wEdit)));
  $$("[data-w-del]").forEach(b => b.onclick = async () => {
    if (!(await confirmAction("Supprimer ce compte serveur ?"))) return;
    try {
      await call(`/waiters/${b.dataset.wDel}`, {method:"DELETE"});
      toast("Serveur supprimé"); loadReglages();
    }
    catch (e) { toast(e.message, true); }
  });
}
async function waiterForm(w=null) {
  const fields = [
    {name:"name", label:"Nom du serveur", value:w?.name, required:true},
    {name:"pay_day", label:"Jour de paie (1–31)", type:"number", min:1, step:1, value:w?.pay_day ?? ""},
  ];
  if (!w) fields.push({name:"password", label:"Mot de passe (optionnel, sinon 1ʳᵉ connexion)",
                       type:"password"});
  const v = await modalForm(w ? "Modifier le serveur" : "Ajouter un serveur", fields,
                            w ? "Enregistrer" : "Ajouter");
  if (!v) return;
  if (v.pay_day === "") v.pay_day = null;
  try {
    if (w) await call(`/waiters/${w.id}`, {method:"PATCH", body:v});
    else await call("/waiters", {method:"POST", body:{...v, password:v.password || null}});
    toast("Serveur enregistré"); loadReglages();
  } catch (e) { toast(e.message, true); }
}
$("#waiter-add").onclick = () => waiterForm();

function renderMenu() {
  const menu = reglagesData.menu;
  const query = menuQuery.trim().toLowerCase();
  const visible = menu.filter(m =>
    (menuFilter === "tout" || m.destination === menuFilter) &&
    (!query || m.name.toLowerCase().includes(query) ||
     (m.category || "").toLowerCase().includes(query)));
  const destIcons = {bar: SET_ICONS.wine, cuisine: SET_ICONS.chef};
  $("#menu-list").innerHTML = ["bar","cuisine"].map(dest => {
    const items = visible.filter(m => m.destination === dest);
    if (!items.length) return "";
    return `
    <div class="reglages-station-head">${destIcons[dest]}<span>${destLabel(dest)}</span></div>
    ${items.map(m => `
      <div class="reglages-row compact">
        ${photoThumb(m)}
        <div class="reglages-row-main">
          <div class="reglages-row-top"><strong>${esc(m.name)}</strong>
            ${m.category ? `<span class="reglages-cat-pill">${esc(m.category)}</span>` : ""}
          </div>
        </div>
        <span class="reglages-price">${mad(m.price)}</span>
        <div class="reglages-actions">
          <button type="button" class="reglages-icon-btn" data-m-edit="${m.id}"
            title="Modifier" aria-label="Modifier">${SET_ICONS.pencil}</button>
          <button type="button" class="reglages-icon-btn danger" data-m-del="${m.id}"
            title="Supprimer" aria-label="Supprimer">${SET_ICONS.trash}</button>
        </div>
      </div>`).join("")}`;
  }).join("") || '<p class="muted">Aucun produit trouvé.</p>';
  $$("[data-m-edit]").forEach(b => b.onclick = () =>
    menuForm(menu.find(m => m.id == b.dataset.mEdit)));
  $$("[data-m-del]").forEach(b => b.onclick = async () => {
    if (!(await confirmAction("Supprimer ce produit du menu ?"))) return;
    try { await call(`/menu/${b.dataset.mDel}`, {method:"DELETE"}); loadReglages(); }
    catch (e) { toast(e.message, true); }
  });
}
async function menuForm(m=null) {
  const v = await modalForm(m ? "Modifier le produit" : "Ajouter au menu", [
    {name:"name", label:"Produit", value:m?.name, required:true},
    {name:"price", label:"Prix (DH)", type:"number", min:0, step:"0.5",
     value:m?.price ?? "", required:true},
    {name:"destination", label:"Préparé par", type:"select",
     value:m?.destination === "cuisine" ? "cuisine" : "bar",
     options:[{value:"bar",label:"Barman (Bar)"},
              {value:"cuisine",label:"Cuisinier (Cuisine)"}]},
    {name:"category", label:"Catégorie (optionnel)", value:m?.category || ""},
    {name:"photo", label:"Photo du produit", type:"photo", value:m?.photo_url},
  ], m ? "Enregistrer" : "Ajouter");
  if (!v) return;
  const {photo, ...body} = v;
  try {
    const item = m
      ? await call(`/menu/${m.id}`, {method:"PATCH", body})
      : await call("/menu", {method:"POST", body});
    if (photo?.file) {
      /* Raw image bytes (no multipart): backend validates type + size. */
      const res = await fetch(`/menu/${item.id}/photo`, {
        method: "POST",
        headers: {"Content-Type": photo.file.type,
                  Authorization: `Bearer ${token}`},
        body: photo.file,
      });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        throw new Error(data.detail || `Photo refusée (${res.status})`);
      }
    } else if (photo?.removed && m?.photo_url) {
      await call(`/menu/${item.id}/photo`, {method:"DELETE"});
    }
    toast("Menu mis à jour"); loadReglages();
  } catch (e) { toast(e.message, true); loadReglages(); }
}
$("#menu-add").onclick = () => menuForm();

function renderTablesSettings() {
  const tables = reglagesData.tables;
  $("#tables-count").textContent =
    `${tables.length} table${tables.length > 1 ? "s" : ""}`;
  $$("[data-table-filter]").forEach(b => {
    const zone = b.dataset.regTableFilter;
    const n = zone === "toutes" ? tables.length
      : tables.filter(t => t.zone === zone).length;
    b.textContent = `${zone === "toutes" ? "Toutes" : zoneLabel(zone)} (${n})`;
  });
  const visible = tables.filter(t =>
    regTableFilter === "toutes" || t.zone === regTableFilter);
  $("#tables-list").innerHTML = visible.map(t => `
    <div class="reglages-table-card">
      <div class="reglages-row-top">
        <strong>Table N° ${t.number}</strong>
        <span class="reglages-zone-badge ${t.zone}">${zoneLabel(t.zone)}</span>
      </div>
      <div class="reglages-table-meta">
        <span class="reglages-capacity">${SET_ICONS.users}${t.capacity} places</span>
        <span class="reglages-status"><span class="dot ${t.status}"></span>${
          t.status === "occupied" ? "Occupée" : "Libre"}</span>
      </div>
      <div class="reglages-actions">
        <button type="button" class="reglages-icon-btn" data-t-qr="${t.id}"
          title="QR menu client" aria-label="QR menu client">${SET_ICONS.qr}</button>
        <button type="button" class="reglages-icon-btn" data-t-edit="${t.id}"
          title="Modifier" aria-label="Modifier">${SET_ICONS.pencil}</button>
        <button type="button" class="reglages-icon-btn danger" data-t-del="${t.id}"
          title="Supprimer" aria-label="Supprimer">${SET_ICONS.trash}</button>
      </div>
    </div>`).join("") || '<p class="muted">Aucune table.</p>';
  $$("[data-t-qr]").forEach(b => b.onclick = () =>
    showTableQr(tables.find(t => t.id == b.dataset.tQr)));
  $$("[data-t-edit]").forEach(b => b.onclick = () =>
    tableForm(tables.find(t => t.id == b.dataset.tEdit)));
  $$("[data-t-del]").forEach(b => b.onclick = async () => {
    if (!(await confirmAction("Supprimer cette table ?"))) return;
    try { await call(`/tables/${b.dataset.tDel}`, {method:"DELETE"}); loadReglages(); }
    catch (e) { toast(e.message, true); }
  });
}
/* Client QR menu: URL built from the current host so the LAN IP the
   caisse was opened with is the one phones will use. If the caisse was
   opened via 127.0.0.1/localhost the QR would be unreachable from a
   phone, so allow saving the PC LAN host (IP:port) as an override.
   Public tunnel (Cloudflare): when a public base URL is set — typed in
   the QR modal (localStorage) or reported by the backend from
   tunnel-url.txt (written by install-cloudflare-tunnel.ps1) — the QR
   uses it, so clients can order on 4G without the café Wi-Fi. */
const QR_HOST_KEY = "cafe-pos-qr-lan-host";
const QR_PUBLIC_KEY = "cafe-pos-qr-public-url";
const qrHostOverride = () =>
  (localStorage.getItem(QR_HOST_KEY) || "").trim().replace(/^https?:\/\//, "").replace(/\/$/, "");
const qrHost = () => qrHostOverride() || location.host;
const normalizePublicUrl = v => {
  v = (v || "").trim().replace(/\/$/, "");
  if (v && !/^https?:\/\//.test(v)) v = `https://${v}`;
  return v;
};
const qrPublicOverride = () =>
  normalizePublicUrl(localStorage.getItem(QR_PUBLIC_KEY) || "");
let serverTunnelUrl = "";       // from GET /system/tunnel-url
let tunnelUrlFetched = false;
async function loadTunnelUrl() {
  if (tunnelUrlFetched) return serverTunnelUrl;
  tunnelUrlFetched = true;
  try {
    const r = await call("/system/tunnel-url");
    serverTunnelUrl = normalizePublicUrl(r.url || "");
  } catch { serverTunnelUrl = ""; }
  return serverTunnelUrl;
}
const qrPublicUrl = () => qrPublicOverride() || serverTunnelUrl;
const qrHostIsLocal = () =>
  !qrPublicUrl() && !qrHostOverride() &&
  ["127.0.0.1", "localhost", "::1"].includes(location.hostname);
const tableMenuUrl = t => qrPublicUrl()
  ? `${qrPublicUrl()}/menu?table=${t.number}`
  : `http://${qrHost()}/menu?table=${t.number}`;
const tableQrImg = t =>
  `/client/qr.svg?url=${encodeURIComponent(tableMenuUrl(t))}`;
function showTableQr(t) {
  if (!t) return;
  /* Pick up the tunnel URL the installer saved on the PC, then
     re-render once so the QR switches to the public link. */
  if (!tunnelUrlFetched) loadTunnelUrl().then(() => showTableQr(t));
  const local = qrHostIsLocal();
  modalHTML(`QR menu — Table N° ${t.number}`, `
    <div class="qr-card">
      <p class="muted">${zoneLabel(t.zone)} · Scannez pour voir le menu
        et commander depuis la table</p>
      ${local ? `<div class="qr-host-warning">⚠ La caisse est ouverte via
        <strong>${esc(location.host)}</strong> : un téléphone ne pourra pas
        ouvrir ce QR. Ouvrez la caisse via l'adresse IP locale du PC
        (ex. http://192.168.1.12:8000) avant d'imprimer, ou saisissez
        cette adresse ci-dessous.</div>` : ""}
      <img src="${tableQrImg(t)}" alt="QR code menu table ${t.number}">
      <p class="qr-url">${esc(tableMenuUrl(t))}</p>
      <div class="qr-host-field">
        <input id="qr-host-input" type="text" inputmode="url"
          placeholder="Adresse IP du PC, ex. 192.168.1.12:8000"
          value="${esc(qrHostOverride())}">
        <button type="button" class="btn" id="qr-host-save">Utiliser</button>
      </div>
      <div class="qr-host-field">
        <input id="qr-public-input" type="text" inputmode="url"
          placeholder="Lien public (tunnel), ex. https://xxx.trycloudflare.com"
          value="${esc(qrPublicOverride())}">
        <button type="button" class="btn" id="qr-public-save">Utiliser</button>
      </div>
      <p class="muted qr-public-note">${qrPublicUrl()
        ? "QR public actif : les clients commandent en 4G, sans le Wi-Fi du café."
        : "Sans lien public, le QR ne marche que sur le Wi-Fi du café. " +
          "Lancez install-cloudflare-tunnel.bat sur le PC pour un lien public."}</p>
      <div class="actions" style="justify-content:center">
        <button type="button" class="btn primary" id="qr-print-one">Imprimer</button>
      </div>
    </div>`);
  $("#qr-host-save").onclick = () => {
    const v = $("#qr-host-input").value.trim();
    if (v) localStorage.setItem(QR_HOST_KEY, v);
    else localStorage.removeItem(QR_HOST_KEY);
    showTableQr(t);
  };
  $("#qr-public-save").onclick = () => {
    const v = normalizePublicUrl($("#qr-public-input").value);
    if (v) localStorage.setItem(QR_PUBLIC_KEY, v);
    else localStorage.removeItem(QR_PUBLIC_KEY);
    showTableQr(t);
  };
  $("#qr-print-one").onclick = () => printQrCards([t]);
}
async function printQrCards(tables) {
  if (qrHostIsLocal()) {
    toast("QR en 127.0.0.1 : ouvrez la caisse via l'IP locale du PC " +
      "(ex. http://192.168.1.12:8000) ou saisissez-la dans le QR d'une " +
      "table avant d'imprimer.", true);
    return;
  }
  let sheet = $(".qr-print-sheet");
  if (!sheet) {
    sheet = document.createElement("div");
    sheet.className = "qr-print-sheet";
    sheet.id = "qr-print-sheet";
    document.body.appendChild(sheet);
  }
  sheet.id = "qr-print-sheet";
  sheet.innerHTML = tables.map(t => `
    <div class="qr-print-card">
      <h2>TABLE N° ${t.number}</h2>
      <p>${zoneLabel(t.zone)} · Scannez pour commander</p>
      <img src="${tableQrImg(t)}" alt="">
      <p class="qr-url">${esc(tableMenuUrl(t))}</p>
    </div>`).join("");
  document.body.classList.add("qr-printing");
  const cleanup = () => document.body.classList.remove("qr-printing");
  window.addEventListener("afterprint", cleanup, {once: true});
  /* Wait for the QR images so the preview is not blank, then print.
     No quick cleanup timer: some browsers render the preview async and
     removing the class early blanks it; afterprint handles cleanup. */
  await Promise.race([
    Promise.all([...sheet.querySelectorAll("img")].map(img =>
      img.complete ? Promise.resolve()
        : new Promise(res => { img.onload = img.onerror = res; }))),
    new Promise(res => setTimeout(res, 3000)),
  ]);
  window.print();
}
$("#qr-print-all").onclick = async () => {
  if (!reglagesData.tables.length) { toast("Aucune table", true); return; }
  await loadTunnelUrl();  // public QR if a tunnel is running
  printQrCards(reglagesData.tables);
};
async function tableForm(t=null) {
  const v = await modalForm(t ? "Modifier la table" : "Ajouter une table", [
    {name:"number", label:"Numéro de table", type:"number", min:1, step:1,
     value:t?.number ?? "", required:true},
    {name:"zone", label:"Emplacement", type:"select", value:t?.zone || "salle",
     options:[{value:"salle",label:"Salle"},{value:"terrasse",label:"Terrasse"}]},
    {name:"capacity", label:"Places", type:"number", min:1, step:1, value:t?.capacity ?? 4},
  ], t ? "Enregistrer" : "Ajouter");
  if (!v) return;
  try {
    if (t) await call(`/tables/${t.id}`, {method:"PATCH", body:v});
    else await call("/tables", {method:"POST", body:v});
    toast("Table enregistrée"); loadReglages();
  } catch (e) { toast(e.message, true); }
}
$("#table-add").onclick = () => tableForm();

/* ---------- boot ---------- */
const loaders = {
  caisse: loadCaisse,
  cuisine: () => loadTickets("cuisine"),
  bar: () => loadTickets("bar"),
  serveur: loadServeur,
  stock: loadStock,
  rapports: loadReport,
  reglages: loadReglages,
};
$("#report-day").value = new Date().toISOString().slice(0, 10);
(async () => {
  if (await ensureSession()) { connectLive(); loadCaisse().catch(e => toast(e.message, true)); }
})();
