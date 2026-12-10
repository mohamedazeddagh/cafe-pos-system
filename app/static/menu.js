/* Café POS — client QR menu (/menu?table=N).
   Same menu as the caisse (same DB rows via /client/menu), luxury
   mobile design shared with the waiter app. No login: the QR code on
   the table carries the table number. */
"use strict";
initTheme($("#theme-btn"));

const tableNumber = Number(new URLSearchParams(location.search).get("table"));
let menu = [];
let addition = null;      // current unpaid addition for this table
let menuFilter = "all", menuQuery = "";
const cart = new Map();   // menu_item_id -> {item, qty, note}
let sending = false;
let lastOrderId = null;   // for the confirmation status polling
let pollTimer = null;

const ICON_COFFEE = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"
  stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
  <path d="M4 9h13v6a5 5 0 0 1-5 5h-3a5 5 0 0 1-5-5Z"/>
  <path d="M17 10.5h1.6a2.9 2.9 0 0 1 0 5.8H17"/>
  <path d="M7.5 2.8c0 1.2-1 1.6-1 2.8M11.5 2.8c0 1.2-1 1.6-1 2.8"/></svg>`;
const ICON_CHEF = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"
  stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
  <path d="M7 13.5A4.5 4.5 0 1 1 8.6 4.9a5.5 5.5 0 0 1 6.8 0A4.5 4.5 0 1 1 17 13.5V18H7Z"/>
  <path d="M7 21h10"/></svg>`;
const ICON_PLUS = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"
  stroke-linecap="round" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>`;
const ICON_MINUS = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"
  stroke-linecap="round" aria-hidden="true"><path d="M5 12h14"/></svg>`;
const ICON_RECEIPT = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"
  stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
  <path d="M6 3h12v18l-2-1.4L14 21l-2-1.4L10 21l-2-1.4L6 21Z"/>
  <path d="M9 8h6M9 12h6"/></svg>`;
const ICON_CHECK = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"
  stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
  <circle cx="12" cy="12" r="9"/><path d="m8.2 12.4 2.6 2.6 5-5.4"/></svg>`;
const ICON_CLOCK = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"
  stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
  <circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>`;

const normText = t => String(t || "").toLowerCase()
  .normalize("NFD").replace(/[\u0300-\u036f]/g, "");

async function load() {
  if (!tableNumber) {
    $("#client-error").innerHTML = `<div class="client-error-card">
      <h2>QR code incomplet</h2>
      <p>Scannez le QR code posé sur votre table pour ouvrir le menu.</p></div>`;
    return;
  }
  try {
    const data = await api(`/client/menu?table=${tableNumber}`);
    $("#cafe-name").textContent = data.cafe_name;
    $("#table-title").textContent = `TABLE N° ${data.table_number}`;
    const zone = $("#table-zone");
    zone.hidden = false;
    zone.textContent = zoneLabel(data.zone);
    zone.className = `order-zone ${data.zone === "terrasse" ? "terrasse" : "salle"}`;
    document.title = `${data.cafe_name} — Menu · Table N° ${data.table_number}`;
    menu = data.menu;
    addition = data.addition;
    $("#menu-tools").hidden = false;
    renderAddition();
    renderMenu();
  } catch (e) {
    $("#client-error").innerHTML = `<div class="client-error-card">
      <h2>Table introuvable</h2>
      <p>${esc(e.message)} — demandez de l'aide à un serveur.</p></div>`;
  }
}

function renderAddition() {
  if (!addition || addition.status !== "open") {
    $("#open-order").innerHTML = "";
    return;
  }
  $("#open-order").innerHTML = `
    <div class="order-bill">
      <div class="order-bill-head">
        <h3><span class="order-bill-icon" aria-hidden="true">${ICON_RECEIPT}</span>
          Votre addition en cours</h3>
        <span class="order-bill-total">${mad(addition.total)}</span>
      </div>
      <div class="order-bill-lines">
        ${addition.items.map(i => `
        <div class="order-bill-line">
          <span class="order-bill-name"><strong>${i.quantity} ×</strong> ${esc(i.name)}
            ${i.note ? `<span class="order-bill-note">(${esc(i.note)})</span>` : ""}</span>
          <span class="order-bill-price">${mad(i.price * i.quantity)}</span>
        </div>`).join("")}
      </div>
      <div class="order-pay-status unpaid">${ICON_CLOCK}<span>Non payée</span>
        <small>Paiement à la caisse</small></div>
    </div>`;
}

const PREP_LABEL = {
  en_preparation: ["En préparation", "Votre commande est en préparation…"],
  pret: ["Prêt", "Votre commande est prête, le serveur arrive !"],
  servi: ["Servi", "Bon appétit !"],
  payee: ["Payée", "Merci de votre visite !"],
};
function renderConfirmation(state) {
  const [title, sub] = PREP_LABEL[state] || PREP_LABEL.en_preparation;
  $("#confirmation").innerHTML = `
    <div class="client-confirm ${state}">
      <span class="client-confirm-icon" aria-hidden="true">
        ${state === "en_preparation" ? ICON_CLOCK : ICON_CHECK}</span>
      <div>
        <strong>Commande envoyée · ${esc(title)}</strong>
        <p>${esc(sub)}</p>
      </div>
    </div>`;
}

function paintFilters() {
  $$("#menu-filters button").forEach(b => {
    const on = b.dataset.menuFilter === menuFilter;
    b.classList.toggle("active", on);
    b.setAttribute("aria-pressed", String(on));
  });
}
$$("#menu-filters button").forEach(b => b.onclick = () => {
  menuFilter = b.dataset.menuFilter;
  paintFilters();
  renderMenu();
});
$("#menu-search").addEventListener("input", e => {
  menuQuery = normText(e.target.value.trim());
  renderMenu();
});

function renderMenu() {
  // Group by destination (Barman / Cuisinier), then by category inside.
  const sections = ["bar", "cuisine"]
    .filter(dest => menuFilter === "all" || menuFilter === dest)
    .map(dest => ({dest, items: menu.filter(m => m.destination === dest &&
      (!menuQuery || normText(`${m.name} ${m.category || ""}`).includes(menuQuery)))}))
    .filter(sec => sec.items.length);
  $("#menu-groups").innerHTML = sections.length ? sections.map(({dest, items}) => `
    <div class="order-section-head">
      <span class="order-section-icon" aria-hidden="true">
        ${dest === "cuisine" ? ICON_CHEF : ICON_COFFEE}</span>
      <span>${destLabel(dest).toUpperCase()}</span>
      <span class="order-section-rule" aria-hidden="true"></span>
    </div>
    <div class="order-products">
      ${items.map(m => {
        const qty = cart.get(m.id)?.qty || 0;
        return `
        <div class="order-product ${qty ? "active" : ""}" data-row="${m.id}">
          ${photoThumb(m, "order")}
          <div class="order-product-info">
            <strong>${esc(m.name)}</strong>
            <span class="order-product-meta">
              ${m.category ? `<span class="order-cat">${esc(m.category)}</span>` : ""}
              <span class="order-price">${mad(m.price)}</span>
            </span>
          </div>
          <div class="qty-ctrl">
            <button type="button" class="qty-btn minus" data-dec="${m.id}"
                    aria-label="Retirer ${esc(m.name)}" ${qty ? "" : "disabled"}>${ICON_MINUS}</button>
            <span class="n ${qty ? "active" : ""}">${qty}</span>
            <button type="button" class="qty-btn plus ${qty ? "active" : ""}" data-inc="${m.id}"
                    aria-label="Ajouter ${esc(m.name)}">${ICON_PLUS}</button>
          </div>
        </div>`;
      }).join("")}
    </div>`).join("")
    : `<p class="order-empty">Aucun produit${menuQuery ? " pour cette recherche" : ""}.</p>`;
  $$("[data-inc]").forEach(b => b.onclick = () => changeQty(+b.dataset.inc, 1));
  $$("[data-dec]").forEach(b => b.onclick = () => changeQty(+b.dataset.dec, -1));
  renderCart();
}

function changeQty(id, delta) {
  const item = menu.find(m => m.id === id);
  const line = cart.get(id) || {item, qty: 0, note: ""};
  line.qty = Math.min(20, line.qty + delta);
  if (line.qty <= 0) cart.delete(id); else cart.set(id, line);
  const qty = cart.get(id)?.qty || 0;
  const row = $(`[data-row="${id}"]`);
  if (row) {
    row.classList.toggle("active", qty > 0);
    const n = row.querySelector(".n");
    n.textContent = qty;
    n.classList.toggle("active", qty > 0);
    row.querySelector(".qty-btn.minus").disabled = !qty;
    row.querySelector(".qty-btn.plus").classList.toggle("active", qty > 0);
  }
  renderCart();
}

function renderCart() {
  const lines = [...cart.values()];
  const count = lines.reduce((s, l) => s + l.qty, 0);
  const total = lines.reduce((s, l) => s + l.item.price * l.qty, 0);
  $("#cart-detail").innerHTML = lines.length ? `
    <div class="order-cart">
      <h3>Votre commande</h3>
      ${lines.map(l => `
        <div class="order-cart-line">
          <div class="order-cart-row">
            <span><strong>${l.qty} ×</strong> ${esc(l.item.name)}
              <span class="order-cat">${destLabel(l.item.destination)}</span></span>
            <strong class="order-price">${mad(l.item.price * l.qty)}</strong>
          </div>
          <input placeholder="Note (sans sucre, bien cuit…)" value="${esc(l.note)}"
                 data-note="${l.item.id}" aria-label="Note pour ${esc(l.item.name)}">
        </div>`).join("")}
      <label for="order-note">Note pour la commande</label>
      <input id="order-note" placeholder="Ex : sans sucre, à emporter…"
             aria-label="Note pour la commande">
      <div class="order-cart-total"><strong>Total</strong>
        <span>${mad(total)}</span></div>
    </div>` : "";
  $$("[data-note]").forEach(inp => inp.oninput = () => {
    const line = cart.get(+inp.dataset.note);
    if (line) line.note = inp.value;
  });
  const bar = $("#cartbar"), btn = $("#send-order");
  bar.hidden = !lines.length;
  btn.disabled = sending;
  btn.innerHTML = sending
    ? `<span>Envoi en cours…</span>`
    : `<span>Commander · ${count} article${count > 1 ? "s" : ""} — ${mad(total)}</span>`;
}

$("#send-order").onclick = async () => {
  if (!cart.size || sending) return;
  sending = true;
  renderCart();
  try {
    const note = $("#order-note")?.value.trim() || null;
    addition = await api("/client/orders", {method: "POST", body: {
      table: tableNumber,
      note,
      items: [...cart.values()].map(l => ({
        menu_item_id: l.item.id, quantity: l.qty,
        note: l.note.trim() || null})),
    }});
    cart.clear();
    lastOrderId = addition.order_id;
    renderMenu();
    renderAddition();
    renderConfirmation(addition.preparation);
    toast("Commande envoyée — merci !");
    window.scrollTo({top: 0, behavior: "smooth"});
    startPolling();
  } catch (e) {
    toast(e.message, true);
  } finally {
    sending = false;
    renderCart();
  }
};

function startPolling() {
  clearInterval(pollTimer);
  pollTimer = setInterval(async () => {
    if (!lastOrderId) return;
    try {
      const state = await api(
        `/client/orders/${lastOrderId}?table=${tableNumber}`);
      addition = state;
      renderAddition();
      renderConfirmation(state.preparation);
      if (state.preparation === "payee" || state.status !== "open") {
        clearInterval(pollTimer);
      }
    } catch { /* keep polling quietly */ }
  }, 5000);
}

load();
