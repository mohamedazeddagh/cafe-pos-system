/* Café POS — standalone waiter phone app (/serveur).
   Login first: pick name from the waiters list + password
   (first login defines the password). Then his zone's tables, menu split
   barman/cuisinier, cart with notes, send order, ready-to-serve,
   bill payment status (paid / not yet — only the cashier encaisses), logout. */
"use strict";
initTheme($("#theme-btn"));

let token = sessionStorage.getItem("waiter-token") || null;
let me = JSON.parse(sessionStorage.getItem("waiter-me") || "null");
let ws = null;
let selectedWaiter = null;
let currentTable = null;      // table object being served
let openOrder = null;         // its open order, if any
let paidNotice = null;        // {table_id,total} just paid by the cashier
let menu = [];
let knownReadyOrderIds = new Set();  // orders already announced as prêt
const cart = new Map();       // menu_item_id -> {item, qty, note}
const call = async (path, opts={}) => {
  try {
    return await api(path, {...opts, token});
  } catch (e) {
    if (e.status === 401 && token) endSession("Session expirée, reconnectez-vous");
    throw e;
  }
};

/* ---------- views ---------- */
function setLoggedInUI(loggedIn, animate=false) {
  const nav = $("#bottom-nav");
  document.body.classList.toggle("logged-in", loggedIn);
  if (!loggedIn) {
    nav.hidden = true;
    nav.classList.remove("enter");
    $("#cartbar").hidden = true;
    return;
  }
  const wasHidden = nav.hidden;
  nav.hidden = false;
  if (animate && wasHidden) {
    nav.classList.remove("enter");
    void nav.offsetWidth; // restart entrance animation
    nav.classList.add("enter");
  }
}
function show(view) {
  $$("section.view").forEach(s => s.classList.toggle("active", s.id === `view-${view}`));
  $$("#bottom-nav button").forEach(b => {
    const active = b.dataset.view === view ||
      (view === "menu" && b.dataset.view === "tables");
    b.classList.toggle("active", active);
    if (active) b.setAttribute("aria-current", "page");
    else b.removeAttribute("aria-current");
  });
  setLoggedInUI(view !== "login" && !!token);
  $("#cartbar").hidden = view !== "menu" || cart.size === 0;
}
$$("#bottom-nav button").forEach(b => b.onclick = () => {
  show(b.dataset.view);
  if (b.dataset.view === "tables") loadTables().catch(e => toast(e.message, true));
  if (b.dataset.view === "ready") loadReady().catch(e => toast(e.message, true));
  if (b.dataset.view === "profil") loadProfile().catch(e => toast(e.message, true));
});

/* ---------- login: selectable waiter cards ---------- */
let waiterOptions = [];
const waiterMeta = w => w.on_shift
  ? `En service · ${zoneLabel(w.shift_zone)}${w.has_password ? "" : " · 1ʳᵉ connexion"}`
  : "Hors service";
const monogram = name => {
  const n = String(name || "?").trim();
  const num = n.match(/(\d+)\s*$/);
  if (num) return (n.slice(0,1).toUpperCase() + num[1]);
  return n.split(/\s+/).slice(0,2).map(x => x.slice(0,1).toUpperCase()).join("") || "?";
};

async function loadWaiterList() {
  waiterOptions = (await api("/waiters")).filter(w => w.active);
  // A selected waiter who went hors service (or vanished) loses the selection.
  if (!waiterOptions.some(w => w.id === selectedWaiter && w.on_shift))
    selectedWaiter = null;
  $("#waiter-cards").innerHTML = waiterOptions.map(w => `
    <button type="button" role="radio" data-waiter="${w.id}"
            class="waiter-card ${w.on_shift ? "on-shift" : "off-shift"} ${selectedWaiter === w.id ? "selected" : ""}"
            aria-checked="${selectedWaiter === w.id}"
            ${w.on_shift ? "" : 'disabled aria-disabled="true" title="Hors service"'}>
      <span class="avatar-wrap">
        <span class="avatar">${esc(monogram(w.name))}</span>
        <span class="status-ring" aria-hidden="true"></span>
      </span>
      <span class="who"><strong>${esc(w.name)}</strong>
        <small>${esc(waiterMeta(w))}</small></span>
      <span class="badge ${w.on_shift ? "ok" : "neutral"}">${w.on_shift ? "en service" : "hors service"}</span>
      <span class="check" aria-hidden="true">✓</span>
    </button>`).join("") ||
    '<p class="empty">Aucun serveur — le caissier doit en ajouter dans Réglages.</p>';
  $$("#waiter-cards [data-waiter]:not(:disabled)").forEach(b => b.onclick = () => {
    selectedWaiter = +b.dataset.waiter;
    $$("#waiter-cards [data-waiter]").forEach(x => {
      const on = x === b;
      x.classList.toggle("selected", on);
      x.setAttribute("aria-checked", String(on));
    });
    $("#login-password").focus();
  });
}
// Keep statuses fresh while on the login screen (shift start/end by cashier).
setInterval(() => {
  if (!token && $("#view-login").classList.contains("active"))
    loadWaiterList().catch(()=>{});
}, 15000);
$("#password-toggle").onclick = () => {
  const input = $("#login-password");
  const show = input.type === "password";
  input.type = show ? "text" : "password";
  $("#password-toggle").setAttribute("aria-label",
    show ? "Masquer le mot de passe" : "Afficher le mot de passe");
  input.focus();
};
$("#login-btn").onclick = async () => {
  if (!selectedWaiter)
    return toast("Sélectionnez votre profil en service", true);
  await loadWaiterList().catch(()=>{});
  if (!selectedWaiter)
    return toast("Ce serveur est hors service", true);
  const password = $("#login-password").value;
  if (!password) return toast("Entrez votre mot de passe", true);
  const btn = $("#login-btn");
  btn.disabled = true;
  try {
    const r = await api("/auth/waiter/login",
      {method:"POST", body:{waiter_id:selectedWaiter, password}});
    token = r.token;
    const waiters = await api("/waiters");
    const w = waiters.find(x => x.id === r.waiter_id);
    me = {id:r.waiter_id, name:r.waiter_name, zone:w?.shift_zone};
    sessionStorage.setItem("waiter-token", token);
    sessionStorage.setItem("waiter-me", JSON.stringify(me));
    enterApp();
  } catch (e) { toast(e.message, true); }
  finally { btn.disabled = false; }
};
$("#login-password").addEventListener("keydown", e => {
  if (e.key === "Enter") $("#login-btn").click();
});
function endSession(message) {
  shiftStartedAt = null;
  token = null; me = null; cart.clear(); selectedWaiter = null;
  readyOrders = []; knownReadyOrderIds = new Set();
  sessionStorage.removeItem("waiter-token");
  sessionStorage.removeItem("waiter-me");
  if (ws) { ws.close(); ws = null; }
  $("#login-password").value = "";
  $("#ws-state").textContent = "hors ligne";
  $("#ws-state").className = "badge neutral";
  show("login");           // also hides the bottom nav
  loadWaiterList().catch(()=>{});
  if (message) toast(message, true);
}
async function enterApp() {
  setLoggedInUI(true, true);
  $("#profil-name").textContent = me.name;
  $("#profil-avatar").textContent = monogram(me.name);
  renderProfilZone();
  paintProfilPrefs();
  connectLive();
  show("tables");
  await loadTables();
  loadReady().catch(()=>{});
}

/* ---------- realtime ---------- */
function connectLive() {
  if (ws) ws.close();
  ws = connectWS(token, ev => {
    $("#ws-state").textContent = "en direct";
    $("#ws-state").className = "badge ok";
    if (ev.type === "ticket_ready" && ev.payload.waiter_name === me.name) {
      // Bar + cuisine are ONE order: announce it once, then the same
      // card updates in place when the second station becomes ready.
      if (!ev.payload.order_id || !knownReadyOrderIds.has(ev.payload.order_id))
        toast(`Prêt à servir — TABLE N° ${ev.payload.table_number}`);
      loadReady().catch(()=>{});
    }
    if (ev.type === "ticket_status" && ev.payload.waiter_name === me.name)
      loadReady().catch(()=>{});
    if (ev.type === "order_created" && ev.payload.waiter_name === me.name)
      loadReady().catch(()=>{});
    if (ev.type === "order_paid") {
      // Cashier encaissed: flip this table's bill to "Payée" live.
      if (currentTable && ev.payload.table_id === currentTable.id &&
          openOrder && ev.payload.order_id === openOrder.id)
        paidNotice = {table_id: currentTable.id,
                      total: ev.payload.total ?? openOrder.total};
      if (ev.payload.waiter_id === me.id)
        toast(`Addition payée — TABLE N° ${ev.payload.table_number}`);
    }
    if (["table_status","order_created","order_paid"].includes(ev.type)) {
      if ($("#view-tables").classList.contains("active")) loadTables().catch(()=>{});
      if (currentTable && $("#view-menu").classList.contains("active"))
        refreshOpenOrder().catch(()=>{});
    }
    if (ev.type === "shift_ended" && ev.payload.waiter_id === me.id)
      toast("Votre service a été terminé par le caissier", true);
  });
}

/* ---------- tables (his zone only) ---------- */
let myTables = [];
let tableFilter = "all";   // all | free | occupied
const ICON_SUN = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"
  stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/>
  <path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>`;
const ICON_PIN = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"
  stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
  <path d="M12 21s-7-5.6-7-11a7 7 0 0 1 14 0c0 5.4-7 11-7 11Z"/><circle cx="12" cy="10" r="2.6"/></svg>`;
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
// Occupied + at least one ready kitchen/bar ticket = "Prête" state.
const tableState = t =>
  t.status !== "occupied" ? "free" : (t.ready_tickets > 0 ? "ready" : "occupied");

function renderTables() {
  const free = myTables.filter(t => t.status !== "occupied").length;
  const occ = myTables.length - free;
  const ready = myTables.filter(t => tableState(t) === "ready").length;
  $("#tables-summary").textContent =
    `${free} Libre${free > 1 ? "s" : ""} · ${occ} Occupée${occ > 1 ? "s" : ""}` +
    (ready ? ` · ${ready} Prête${ready > 1 ? "s" : ""}` : "");
  $$("#table-filters button").forEach(b => {
    const on = b.dataset.filter === tableFilter;
    b.classList.toggle("active", on);
    b.setAttribute("aria-pressed", String(on));
  });
  const shown = myTables.filter(t =>
    tableFilter === "all" ||
    (tableFilter === "free" ? t.status !== "occupied" : t.status === "occupied"));
  $("#my-tables").innerHTML = shown.map(t => {
    const state = tableState(t);
    const pill = state === "free" ? "Libre" : state === "ready" ? "Prête" : "Occupée";
    return `
    <button type="button" class="my-table-card ${state}" data-table="${t.id}"
            aria-label="Table N° ${t.number}, ${pill}">
      <span class="card-top">
        <span class="num">N° ${t.number}</span>
        <span class="status-dot" aria-hidden="true"></span>
      </span>
      <span class="card-meta">${ICON_USERS}<span>${t.capacity} places</span></span>
      ${state !== "free" && t.open_order_created_at ? `
      <span class="card-meta elapsed">${ICON_CLOCK}
        <span data-since="${esc(t.open_order_created_at)}">${elapsedLabel(t.open_order_created_at)}</span>
      </span>` : ""}
      <span class="card-foot">
        <span class="card-pills">
          <span class="status-pill ${state}">${pill}</span>
          ${state !== "free" ? '<span class="status-pill unpaid">Non payée</span>' : ""}
        </span>
        ${state === "free"
          ? '<span class="open-cue">Ouvrir <span aria-hidden="true">›</span></span>'
          : `<span class="card-total">${mad(t.open_order_total ?? 0)}</span>`}
      </span>
    </button>`;
  }).join("") || `<p class="empty">${myTables.length
    ? "Aucune table dans ce filtre." : "Aucune table dans votre zone."}</p>`;
  $$("#my-tables [data-table]").forEach(c => c.onclick = () =>
    openTable(myTables.find(t => t.id == c.dataset.table)));
}
$$("#table-filters button").forEach(b => b.onclick = () => {
  tableFilter = b.dataset.filter;
  renderTables();
});
// Keep occupied timers ticking without a refetch.
setInterval(() => {
  if (!$("#view-tables").classList.contains("active")) return;
  $$("#my-tables [data-since]").forEach(el =>
    el.textContent = elapsedLabel(el.dataset.since));
}, 30000);

async function loadTables() {
  const waiters = await api("/waiters");
  const w = waiters.find(x => x.id === me.id);
  if (w) { me.zone = w.shift_zone; sessionStorage.setItem("waiter-me", JSON.stringify(me)); }
  const pill = $("#zone-pill");
  pill.hidden = !me.zone;
  if (me.zone)
    pill.innerHTML = `${me.zone === "terrasse" ? ICON_SUN : ICON_PIN}<span>${zoneLabel(me.zone)}</span>`;
  renderProfilZone();
  myTables = await call(`/tables${me.zone ? `?zone=${me.zone}` : ""}`);
  renderTables();
}
$("#refresh-tables").onclick = async () => {
  const btn = $("#refresh-tables");
  if (btn.classList.contains("spinning")) return;
  btn.classList.add("spinning");
  btn.disabled = true;
  try { await loadTables(); }
  catch (e) { toast(e.message, true); }
  finally {
    setTimeout(() => { btn.classList.remove("spinning"); btn.disabled = false; }, 450);
  }
};
$("#back-tables").onclick = () => { cart.clear(); paidNotice = null; show("tables"); loadTables().catch(()=>{}); };

/* ---------- menu + cart + bill ---------- */
let menuFilter = "all";    // all | bar | cuisine (no Caisse station)
let menuQuery = "";
let billCollapsed = null;  // null = auto (collapsed when > 4 lines)
let sendingOrder = false;
const svgIcon = paths => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor"
  stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${paths}</svg>`;
const ICON_RECEIPT = svgIcon(`<path d="M5 3h14v18l-2.3-1.6L14.4 21l-2.4-1.6L9.6 21l-2.3-1.6L5 21Z"/>
  <path d="M9 8h6M9 12h6"/>`);
const ICON_CHECK = svgIcon(`<circle cx="12" cy="12" r="9"/><path d="m8.2 12.4 2.6 2.6 5-5.4"/>`);
const ICON_SEND = svgIcon(`<path d="m22 2-7 20-4-9-9-4Z"/><path d="M22 2 11 13"/>`);
const ICON_MINUS = svgIcon(`<path d="M5 12h14"/>`);
const ICON_PLUS = svgIcon(`<path d="M12 5v14M5 12h14"/>`);
const ICON_CHEVRON = svgIcon(`<path d="m6 9 6 6 6-6"/>`);
const normText = t => String(t || "").toLowerCase()
  .normalize("NFD").replace(/[\u0300-\u036f]/g, "");

async function openTable(table) {
  currentTable = table;
  paidNotice = null;
  cart.clear();
  menuFilter = "all"; menuQuery = ""; billCollapsed = null;
  $("#menu-search").value = "";
  paintMenuFilters();
  $("#menu-title").textContent = `TABLE N° ${table.number}`;
  const zone = $("#menu-zone");
  zone.hidden = false;
  zone.textContent = zoneLabel(table.zone);
  zone.className = `order-zone ${table.zone === "terrasse" ? "terrasse" : "salle"}`;
  show("menu");
  menu = await call("/menu");
  await refreshOpenOrder();
  renderMenu();
}
async function refreshOpenOrder() {
  const orders = await call("/orders/open");
  openOrder = orders.find(o => o.table_id === currentTable.id) || null;
  renderBill();
}
function renderBill() {
  if (!openOrder) {
    // Just encaissed by the cashier while the waiter was on this table.
    $("#open-order").innerHTML =
      paidNotice && currentTable && paidNotice.table_id === currentTable.id ? `
    <div class="order-bill paid">
      <div class="order-bill-head">
        <h3><span class="order-bill-icon" aria-hidden="true">${ICON_RECEIPT}</span>
          Addition payée</h3>
        <span class="order-bill-total paid">${mad(paidNotice.total)}</span>
      </div>
      <div class="order-pay-status paid">${ICON_CHECK}<span>Payée</span>
        <small>Encaissée à la caisse · table libre</small></div>
    </div>` : "";
    return;
  }
  const items = openOrder.items;
  const collapsible = items.length > 4;
  const collapsed = collapsible && (billCollapsed ?? true);
  const statusClass = st =>
    st === "ready" ? "ready" : st === "served" ? "served" : "pending";
  $("#open-order").innerHTML = `
    <div class="order-bill">
      <div class="order-bill-head">
        <h3><span class="order-bill-icon" aria-hidden="true">${ICON_RECEIPT}</span>
          Addition en cours</h3>
        <span class="order-bill-total">${mad(openOrder.total)}</span>
      </div>
      <div class="order-bill-lines" ${collapsed ? "hidden" : ""}>
        ${items.map(i => `
        <div class="order-bill-line">
          <span class="order-bill-name"><strong>${i.quantity} ×</strong> ${esc(i.name)}
            ${i.note ? `<span class="order-bill-note">(${esc(i.note)})</span>` : ""}</span>
          <span class="order-status ${statusClass(i.status)}">${statusLabel(i.status)}</span>
          <span class="order-bill-price">${mad(i.price * i.quantity)}</span>
        </div>`).join("")}
      </div>
      ${collapsible ? `
      <button type="button" class="order-bill-toggle" id="bill-toggle"
              aria-expanded="${!collapsed}">
        <span>${collapsed ? `Voir les ${items.length} articles` : "Réduire"}</span>
        <span class="order-bill-chevron ${collapsed ? "" : "up"}" aria-hidden="true">${ICON_CHEVRON}</span>
      </button>` : ""}
      <div class="order-pay-status unpaid">${ICON_CLOCK}<span>Non payée</span>
        <small>En attente de paiement à la caisse</small></div>
    </div>`;
  const toggle = $("#bill-toggle");
  if (toggle) toggle.onclick = () => { billCollapsed = !collapsed; renderBill(); };
}
function paintMenuFilters() {
  $$("#menu-filters button").forEach(b => {
    const on = b.dataset.menuFilter === menuFilter;
    b.classList.toggle("active", on);
    b.setAttribute("aria-pressed", String(on));
  });
}
$$("#menu-filters button").forEach(b => b.onclick = () => {
  menuFilter = b.dataset.menuFilter;
  paintMenuFilters();
  renderMenu();
});
$("#menu-search").addEventListener("input", e => {
  menuQuery = normText(e.target.value.trim());
  renderMenu();
});
function renderMenu() {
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
            <span class="n ${qty ? "active" : ""}" id="qty-${m.id}">${qty}</span>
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
  const line = cart.get(id) || {item, qty:0, note:""};
  line.qty += delta;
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
      <h3>Panier</h3>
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
      <div class="order-cart-total"><strong>Total</strong>
        <span>${mad(total)}</span></div>
    </div>` : "";
  $$("[data-note]").forEach(inp => inp.oninput = () => {
    const line = cart.get(+inp.dataset.note);
    if (line) line.note = inp.value;
  });
  const bar = $("#cartbar"), btn = $("#send-order");
  bar.hidden = !lines.length || !$("#view-menu").classList.contains("active");
  btn.disabled = sendingOrder;
  btn.innerHTML = sendingOrder
    ? `<span>Envoi en cours…</span>`
    : `${ICON_SEND}<span>Envoyer en préparation · ${count} article${count > 1 ? "s" : ""} — ${mad(total)}</span>`;
}
$("#send-order").onclick = async () => {
  if (!cart.size || sendingOrder) return;
  sendingOrder = true;
  renderCart();
  try {
    const order = await call("/orders", {method:"POST", body:{
      table_id: currentTable.id,
      items: [...cart.values()].map(l => ({
        menu_item_id:l.item.id, quantity:l.qty, note:l.note || null}))}});
    cart.clear();
    paidNotice = null;
    openOrder = order;
    toast(`Commande envoyée — TABLE N° ${order.table_number} (tickets bar/cuisine)`);
    renderMenu();
    renderBill();
  } catch (e) { toast(e.message, true); }
  finally { sendingOrder = false; renderCart(); }
};

/* ---------- ready to serve ---------- */
/* One card per ORDER, not per ticket: bar + cuisine tickets of the same
   order are a single announcement. A card appears as soon as any part
   is ready and updates in place (Bar prêt / Cuisine en préparation…)
   until every ready part has been served. */
let readyOrders = [];
let readyFilter = "all";   // all | bar | cuisine
const ICON_COFFEE = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"
  stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
  <path d="M4 9h13v6a5 5 0 0 1-5 5h-3a5 5 0 0 1-5-5Z"/>
  <path d="M17 10.5h1.6a2.9 2.9 0 0 1 0 5.8H17"/>
  <path d="M7.5 2.8c0 1.2-1 1.6-1 2.8M11.5 2.8c0 1.2-1 1.6-1 2.8"/></svg>`;
const ICON_CHEF = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"
  stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
  <path d="M7 13.5A4.5 4.5 0 1 1 8.6 4.9a5.5 5.5 0 0 1 6.8 0A4.5 4.5 0 1 1 17 13.5V18H7Z"/>
  <path d="M7 21h10"/></svg>`;
const ICON_CHECK_CIRCLE = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"
  stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
  <circle cx="12" cy="12" r="9"/><path d="m8.2 12.4 2.6 2.6 5-5.4"/></svg>`;
const ICON_BELL_CHECK = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"
  stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
  <path d="M18 9a6 6 0 0 0-12 0c0 6-2.5 7-2.5 7h17S18 15 18 9"/>
  <path d="M10 20a2.2 2.2 0 0 0 4 0"/><path d="m9.2 12.2 2 2 3.6-3.8"/></svg>`;
const readySince = t => t.ready_at || t.created_at;
const stationStateLabel = state => ({
  ready: "Prêt", preparing: "En préparation", partial: "Partiellement prêt",
}[state] || state);

/* Group bar/cuisine tickets by order_id. Only orders with at least one
   ready ticket are announced; pending/preparing tickets of the same
   order ride along so the card can show each station's state. */
function groupReadyOrders(tickets) {
  const byOrder = new Map();
  for (const t of tickets) {
    if (t.kind !== "bar" && t.kind !== "cuisine") continue;
    if (!byOrder.has(t.order_id)) byOrder.set(t.order_id, {
      order_id: t.order_id, table_number: t.table_number, zone: t.zone,
      waiter_name: t.waiter_name, tickets: [],
    });
    byOrder.get(t.order_id).tickets.push(t);
  }
  const kindOrder = {bar: 0, cuisine: 1};
  const groups = [];
  for (const g of byOrder.values()) {
    const ready = g.tickets.filter(t => t.status === "ready");
    if (!ready.length) continue;
    g.tickets.sort((a, b) =>
      kindOrder[a.kind] - kindOrder[b.kind] || a.id - b.id);
    g.ready_tickets = ready;
    g.ready_since = ready.map(readySince)
      .sort((a, b) => new Date(a) - new Date(b))[0];
    g.has_preparing = g.tickets.some(t => t.status !== "ready");
    g.stations = ["bar", "cuisine"].flatMap(kind => {
      const own = g.tickets.filter(t => t.kind === kind);
      if (!own.length) return [];
      const hasReady = own.some(t => t.status === "ready");
      const hasPreparing = own.some(t => t.status !== "ready");
      return [{kind, has_ready: hasReady,
        state: hasReady && hasPreparing ? "partial"
          : hasReady ? "ready" : "preparing"}];
    });
    // Items combined, labelled by station + that part's state.
    g.sections = g.tickets.map(t => ({
      kind: t.kind,
      state: t.status === "ready" ? "ready" : "preparing",
      items: t.items,
    }));
    groups.push(g);
  }
  return groups.sort((a, b) => new Date(a.ready_since) - new Date(b.ready_since));
}

function renderReady() {
  const pill = $("#ready-pill");
  pill.hidden = !readyOrders.length;
  pill.textContent = readyOrders.length;
  const count = $("#ready-count");
  count.hidden = !readyOrders.length;
  count.textContent = readyOrders.length === 1
    ? "1 commande" : `${readyOrders.length} commandes`;
  const stationReady = (g, kind) =>
    g.stations.some(st => st.kind === kind && st.has_ready);
  const counts = {all: readyOrders.length,
    bar: readyOrders.filter(g => stationReady(g, "bar")).length,
    cuisine: readyOrders.filter(g => stationReady(g, "cuisine")).length};
  $$("#ready-filters button").forEach(b => {
    const f = b.dataset.readyFilter;
    b.textContent = `${f === "all" ? "Tout" : kindLabel(f)} (${counts[f]})`;
    const on = f === readyFilter;
    b.classList.toggle("active", on);
    b.setAttribute("aria-pressed", String(on));
  });
  const shown = readyOrders.filter(g =>
    readyFilter === "all" || stationReady(g, readyFilter));
  if (!shown.length) {
    $("#ready-list").innerHTML = `
      <div class="ready-empty">
        <span class="ready-empty-icon" aria-hidden="true">${ICON_BELL_CHECK}</span>
        <p>${readyOrders.length
          ? "Aucune commande prête à ce poste."
          : "Aucune commande prête pour le moment"}</p>
      </div>`;
    return;
  }
  $("#ready-list").innerHTML = shown.map(g => `
    <article class="ready-card" data-order="${g.order_id}">
      <div class="ready-card-head">
        <div class="ready-table-row">
          <span class="ready-tableno">TABLE N° ${g.table_number}</span>
          <span class="ready-zone">${g.zone === "terrasse" ? ICON_SUN : ICON_PIN}
            <span>${zoneLabel(g.zone)}</span></span>
        </div>
        <span class="ready-stations">
          ${g.stations.map(st => `
          <span class="ready-station${st.state === "preparing" ? " is-preparing" : ""}">
            ${st.kind === "cuisine" ? ICON_CHEF : ICON_COFFEE}
            <span>${kindLabel(st.kind)} · ${stationStateLabel(st.state)}</span>
            <span class="dot" aria-hidden="true"></span>
          </span>`).join("")}
        </span>
      </div>
      <p class="ready-meta">${timeOf(g.ready_since)} ·
        <span data-ready-since="${esc(g.ready_since)}">Prêt depuis ${elapsedLabel(g.ready_since)}</span></p>
      <div class="ready-items">
        ${g.sections.map(sec => `
        <div class="ready-section">
          <p class="ready-section-title">${kindLabel(sec.kind)} · ${stationStateLabel(sec.state)}</p>
          ${sec.items.map(i => `
          <div class="ready-item">
            <span class="ready-qty">${i.quantity} ×</span>
            <span class="ready-item-name">${esc(i.name)}
              ${i.note ? `<span class="ready-note">(${esc(i.note)})</span>` : ""}</span>
          </div>`).join("")}
        </div>`).join("")}
      </div>
      <button type="button" class="ready-served"
        data-served-ids="${g.ready_tickets.map(t => t.id).join(",")}"
        data-has-preparing="${g.has_preparing ? "1" : ""}">
        ${ICON_CHECK_CIRCLE}<span>Marquer comme servi</span></button>
    </article>`).join("");
  $$("#ready-list [data-served-ids]").forEach(b => b.onclick = async () => {
    b.disabled = true;
    try {
      // One tap serves every ready part of the order (bar + cuisine).
      await Promise.all(b.dataset.servedIds.split(",").map(id =>
        call(`/tickets/${id}/status`, {method:"PATCH", body:{status:"served"}})));
      const card = b.closest(".ready-card");
      if (card && !b.dataset.hasPreparing &&
          !matchMedia("(prefers-reduced-motion: reduce)").matches) {
        card.classList.add("served-out");
        await new Promise(r => setTimeout(r, 330));
      }
      await loadReady();
    } catch (e) { b.disabled = false; toast(e.message, true); }
  });
}
async function loadReady() {
  // Ready parts announce the order; pending/preparing parts of the same
  // order show as "en préparation" on that same single card.
  const lists = await Promise.all(["ready", "pending", "preparing"].map(status =>
    call(`/tickets?status=${status}`)));
  const byId = new Map();
  for (const t of lists.flat())
    if (t.waiter_name === me.name) byId.set(t.id, t);
  readyOrders = groupReadyOrders([...byId.values()]);
  knownReadyOrderIds = new Set(readyOrders.map(g => g.order_id));
  renderReady();
}
$$("#ready-filters button").forEach(b => b.onclick = () => {
  readyFilter = b.dataset.readyFilter;
  renderReady();
});
// Keep "Prêt depuis" ticking without a refetch.
setInterval(() => {
  if (!$("#view-ready").classList.contains("active")) return;
  $$("#ready-list [data-ready-since]").forEach(el =>
    el.textContent = `Prêt depuis ${elapsedLabel(el.dataset.readySince)}`);
}, 30000);
$("#refresh-ready").onclick = async () => {
  const btn = $("#refresh-ready");
  if (btn.classList.contains("spinning")) return;
  btn.classList.add("spinning");
  btn.disabled = true;
  try { await loadReady(); }
  catch (e) { toast(e.message, true); }
  finally {
    setTimeout(() => { btn.classList.remove("spinning"); btn.disabled = false; }, 450);
  }
};

/* ---------- profil ---------- */
function renderProfilZone() {
  const badge = $("#profil-zone");
  if (!me?.zone) { badge.innerHTML = ""; return; }
  badge.innerHTML =
    `${me.zone === "terrasse" ? ICON_SUN : ICON_PIN}<span>Zone : ${zoneLabel(me.zone)}</span>`;
}
let shiftStartedAt = null;   // active shift start (cashier started the service)
const parseServerDate = iso =>
  new Date(/(Z|[+-]\d{2}:?\d{2})$/.test(iso) ? iso : `${iso}Z`);
function paintShiftElapsed() {
  const el = $("#stat-shift-elapsed");
  if (!shiftStartedAt) { el.textContent = "—"; return; }
  const secs = Math.max(0,
    Math.floor((Date.now() - parseServerDate(shiftStartedAt)) / 1000));
  const h = Math.floor(secs / 3600);
  const m = String(Math.floor(secs % 3600 / 60)).padStart(2, "0");
  const sec = String(secs % 60).padStart(2, "0");
  el.textContent = `${h}:${m}:${sec}`;
}
async function loadProfile() {
  const p = await call("/auth/waiter/profile");
  me.name = p.name;
  if (p.zone) me.zone = p.zone;
  sessionStorage.setItem("waiter-me", JSON.stringify(me));
  $("#profil-name").textContent = p.name;
  $("#profil-avatar").textContent = monogram(p.name);
  renderProfilZone();
  $("#profil-service-pill").hidden = !p.shift_started_at;
  shiftStartedAt = p.shift_started_at || null;
  paintShiftElapsed();
  $("#stat-orders").textContent = p.orders_taken;
  paintProfilPrefs();
}
// Live service counter, ticking every second while Profil is open.
setInterval(() => {
  if ($("#view-profil").classList.contains("active")) paintShiftElapsed();
}, 1000);
// Keep the orders counter fresh while Profil stays open.
setInterval(() => {
  if (token && $("#view-profil").classList.contains("active"))
    loadProfile().catch(()=>{});
}, 30000);
function paintProfilPrefs() {
  $("#pref-theme-value").textContent =
    document.documentElement.dataset.theme === "dark" ? "Sombre" : "Clair";
}
$("#pref-theme").onclick = () => {
  $("#theme-btn").click();   // stays in sync with the header Sombre toggle
  paintProfilPrefs();
};
$("#theme-btn").addEventListener("click", paintProfilPrefs);
$("#logout-btn").onclick = async () => {
  if (await confirmAction("Se déconnecter ?")) endSession();
};

/* ---------- boot ---------- */
(async () => {
  setLoggedInUI(false);
  if (token && me) {
    try {
      await api("/auth/me", {token});
      enterApp();
      return;
    } catch {
      token = null; me = null;
      sessionStorage.removeItem("waiter-token");
      sessionStorage.removeItem("waiter-me");
    }
  }
  show("login");
  loadWaiterList().catch(e => toast(e.message, true));
})();
