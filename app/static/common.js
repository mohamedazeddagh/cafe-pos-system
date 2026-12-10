/* Café POS — shared helpers (no dependencies, offline LAN). */
"use strict";
const $ = (s, el=document) => el.querySelector(s);
const $$ = (s, el=document) => [...el.querySelectorAll(s)];
const esc = s => String(s ?? "").replace(/[&<>"']/g, c =>
  ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const mad = n => `${Number(n).toFixed(2).replace(/\.00$/, "")} DH`;
const zoneLabel = z => z === "terrasse" ? "Terrasse" : "Salle";
const destLabel = d => ({bar:"Barman", cuisine:"Cuisinier", caisse:"Barman"})[d] || d;
const kindLabel = k => ({serveur:"Serveur", bar:"Bar", cuisine:"Cuisine", caisse:"Caisse"})[k] || k;
const statusLabel = s => ({pending:"En attente", preparing:"En préparation",
  ready:"Prêt", served:"Servi"})[s] || s;
const timeOf = iso => new Date(iso).toLocaleTimeString("fr-FR",
  {hour:"2-digit", minute:"2-digit"});

/* Product photo thumbnail with elegant initial placeholder behind it
   (shown when there is no photo, or if the image fails to load). */
function photoThumb(item, cls="") {
  const initial = esc((item?.name || "?").trim().slice(0, 1).toUpperCase());
  const img = item?.photo_url
    ? `<img src="${esc(item.photo_url)}" alt="" loading="lazy"
         onerror="this.remove()">` : "";
  return `<span class="product-photo ${cls}" aria-hidden="true">
    <span class="product-photo-initial">${initial}</span>${img}</span>`;
}

/* theme: white by default, toggle persisted */
function initTheme(btn) {
  const saved = localStorage.getItem("cafe-theme");
  if (saved) document.documentElement.dataset.theme = saved;
  const paint = () => {
    const dark = document.documentElement.dataset.theme === "dark";
    /* Icon-only toggle (serveur header): keep the SVG, label via aria/title.
       Icon + label toggle (caisse): update only the label span.
       Plain text toggle: keep the visible label. */
    const label = btn.querySelector(".theme-label");
    if (label) label.textContent = dark ? "Clair" : "Sombre";
    else if (!btn.querySelector("svg")) btn.textContent = dark ? "☀ Clair" : "☾ Sombre";
    btn.setAttribute("aria-pressed", String(dark));
    btn.setAttribute("aria-label", dark ? "Clair" : "Sombre");
    btn.title = dark ? "Clair" : "Sombre";
  };
  paint();
  btn.onclick = () => {
    const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    localStorage.setItem("cafe-theme", next);
    paint();
  };
}

/* toast */
let toastTimer;
function toast(msg, isError=false) {
  const el = $("#toast");
  el.textContent = msg;
  el.className = "show" + (isError ? " error" : "");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.className = "", 3400);
}

/* API client: token kept in sessionStorage by each page */
async function api(path, {method="GET", body, token, headers={}} = {}) {
  const res = await fetch(path, {
    method,
    headers: {"Content-Type":"application/json",
              ...(token ? {Authorization:`Bearer ${token}`} : {}), ...headers},
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (res.status === 204) return null;
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = new Error(data.detail || `Erreur ${res.status}`);
    err.status = res.status;
    throw err;
  }
  return data;
}

/* WebSocket with auto-reconnect; onEvent({type, payload}) */
function connectWS(token, onEvent) {
  let ws, closed = false, ping;
  const open = () => {
    if (closed || !token) return;
    const proto = location.protocol === "https:" ? "wss" : "ws";
    ws = new WebSocket(`${proto}://${location.host}/ws?token=${encodeURIComponent(token)}`);
    ws.onmessage = e => { try { onEvent(JSON.parse(e.data)); } catch {} };
    ws.onopen = () => { ping = setInterval(() => ws.readyState === 1 && ws.send("ping"), 25000); };
    ws.onclose = () => { clearInterval(ping); if (!closed) setTimeout(open, 3000); };
    ws.onerror = () => ws.close();
  };
  open();
  return { close() { closed = true; clearInterval(ping); ws && ws.close(); } };
}

/* Generic modal form. fields: [{name,label,type,value,options,min,step,required,placeholder}]
   type:"photo" renders a photo picker with preview; its value resolves as
   {file: File|null, removed: bool} (value = current photo_url).
   Resolves with values object, or null if cancelled. */
function modalForm(title, fields, submitLabel="Valider") {
  return new Promise(resolve => {
    const overlay = $("#overlay"), box = $("#modal-box");
    box.innerHTML = `<h2>${esc(title)}</h2><form id="modal-form">` +
      fields.map(f => {
        const req = f.required ? "required" : "";
        if (f.type === "photo") return `<label>${esc(f.label)}</label>
          <div class="photo-picker" data-photo-field="${f.name}">
            <span class="product-photo large">
              <span class="product-photo-initial">+</span>
              ${f.value ? `<img src="${esc(f.value)}" alt="" onerror="this.remove()">` : ""}
            </span>
            <div class="photo-picker-actions">
              <button type="button" class="btn small" data-photo-choose>
                ${f.value ? "Changer la photo" : "Ajouter une photo"}</button>
              <button type="button" class="btn small danger" data-photo-remove
                ${f.value ? "" : "hidden"}>Retirer</button>
              <span class="muted small">JPG, PNG ou WebP · 5 Mo max</span>
            </div>
            <input type="file" accept="image/jpeg,image/png,image/webp" hidden>
          </div>`;
        if (f.type === "select") return `<label>${esc(f.label)}</label>
          <select name="${f.name}" ${req}>${f.options.map(o =>
            `<option value="${esc(o.value)}" ${String(o.value)===String(f.value)?"selected":""}>${esc(o.label)}</option>`).join("")}</select>`;
        return `<label>${esc(f.label)}</label>
          <input name="${f.name}" type="${f.type||"text"}" value="${esc(f.value ?? "")}"
            ${f.min!==undefined?`min="${f.min}"`:""} ${f.step?`step="${f.step}"`:""}
            ${f.placeholder?`placeholder="${esc(f.placeholder)}"`:""} ${req}
            ${f.type==="password"?'autocomplete="off"':""}>`;
      }).join("") +
      `<div class="actions"><button type="button" class="btn" id="modal-cancel">Annuler</button>
       <button type="submit" class="btn primary">${esc(submitLabel)}</button></div></form>`;
    overlay.classList.add("open");
    const first = box.querySelector("input:not([type=file]),select");
    first && first.focus();
    /* photo picker state per field: chosen File and/or removal flag */
    const photoState = {};
    box.querySelectorAll("[data-photo-field]").forEach(wrap => {
      const state = photoState[wrap.dataset.photoField] =
        {file: null, removed: false, previewUrl: null};
      const input = wrap.querySelector("input[type=file]");
      const frame = wrap.querySelector(".product-photo");
      const chooseBtn = wrap.querySelector("[data-photo-choose]");
      const removeBtn = wrap.querySelector("[data-photo-remove]");
      chooseBtn.onclick = () => input.click();
      input.onchange = () => {
        const file = input.files[0];
        if (!file) return;
        if (!["image/jpeg", "image/png", "image/webp"].includes(file.type)) {
          toast("Format non accepté : utilisez une image JPG, PNG ou WebP", true);
          input.value = ""; return;
        }
        if (file.size > 5 * 1024 * 1024) {
          toast("Image trop lourde (5 Mo maximum)", true);
          input.value = ""; return;
        }
        state.file = file; state.removed = false;
        if (state.previewUrl) URL.revokeObjectURL(state.previewUrl);
        state.previewUrl = URL.createObjectURL(file);
        frame.querySelector("img")?.remove();
        const img = document.createElement("img");
        img.src = state.previewUrl; img.alt = "";
        frame.appendChild(img);
        chooseBtn.textContent = "Changer la photo";
        removeBtn.hidden = false;
      };
      removeBtn.onclick = () => {
        state.file = null; state.removed = true;
        input.value = "";
        frame.querySelector("img")?.remove();
        chooseBtn.textContent = "Ajouter une photo";
        removeBtn.hidden = true;
      };
    });
    const done = v => {
      Object.values(photoState).forEach(s =>
        s.previewUrl && URL.revokeObjectURL(s.previewUrl));
      overlay.classList.remove("open"); box.innerHTML = ""; resolve(v);
    };
    $("#modal-cancel").onclick = () => done(null);
    overlay.onclick = e => { if (e.target === overlay) done(null); };
    $("#modal-form").onsubmit = e => {
      e.preventDefault();
      const values = {};
      for (const f of fields) {
        if (f.type === "photo") {
          const s = photoState[f.name] || {};
          values[f.name] = {file: s.file || null, removed: !!s.removed};
          continue;
        }
        let v = e.target.elements[f.name].value;
        if (f.type === "number") v = v === "" ? null : Number(v);
        values[f.name] = v;
      }
      done(values);
    };
  });
}

function modalHTML(title, html) {
  const overlay = $("#overlay"), box = $("#modal-box");
  box.innerHTML = `<h2>${esc(title)}</h2>${html}
    <div class="actions"><button class="btn primary" id="modal-ok">Fermer</button></div>`;
  overlay.classList.add("open");
  $("#modal-ok").onclick = () => { overlay.classList.remove("open"); box.innerHTML = ""; };
  overlay.onclick = e => { if (e.target === overlay) $("#modal-ok").click(); };
}

async function confirmAction(msg) {
  const v = await modalForm(msg, [], "Confirmer");
  return v !== null;
}
