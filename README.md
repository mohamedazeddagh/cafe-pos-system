# Café POS — Backend

Backend foundation for the café POS: central cashier web app (Caisse, Cuisine,
Bar, Serveur, Stock, Rapports, Réglages) + standalone waiter phone app, talking to one
local server on the café LAN. Works **offline**: FastAPI + SQLite, no cloud,
no Node required.

## Stack

- Python 3.12, FastAPI, Uvicorn, SQLAlchemy, Pydantic (only dependencies)
- SQLite database file (`cafe_pos.db` by default)
- Passwords: PBKDF2-HMAC-SHA256 (stdlib). Waiter passwords also kept encrypted
  (key from `CAFE_SECRET_KEY`) so the cashier can view them in Réglages after
  re-entering the cashier code — never stored in plaintext.
- Auth: HMAC-signed bearer tokens (stdlib), 12 h by default.
- Realtime: WebSocket `/ws?token=...` broadcasting `order_created`,
  `ticket_ready`, `ticket_status`, `table_status`, `order_paid`,
  `shift_started`, `shift_ended`, `stock_low`.

## Menu client QR (commande depuis la table)

Chaque table a un QR code : le client le scanne et ouvre
`http://<IP-du-PC>:8000/menu?table=N` — menu luxe mobile, **exactement
le même menu que la caisse** (mêmes produits, photos, prix, postes
Barman/Cuisinier). Il commande depuis sa table ; les billets partent
au bar/cuisine comme une commande serveur, la table passe occupée, la
commande apparaît dans le panneau Commande de la caisse avec le badge
« Commande client QR », et le client voit son addition en cours +
l'état (en préparation / prêt). Le serveur assigné est celui en
service dans la zone de la table (sinon tout serveur en service, sinon
le premier serveur actif — la commande est toujours acceptée).
QR codes à imprimer : **Réglages → Tables & Zones** → icône QR par
table, ou bouton « QR menus » pour toutes les tables (l'URL utilise
l'adresse avec laquelle la caisse est ouverte : ouvrir la caisse via
l'IP LAN du PC avant d'imprimer). Aucune dépendance ajoutée : le QR
est généré en Python pur (`app/qr.py`, SVG).

### Lien public (tunnel) : commander en 4G, sans le Wi-Fi du café

Par défaut le QR ne marche que si le téléphone du client est sur le
Wi-Fi du café (adresse LAN du PC). Pour que les clients commandent en
**4G, sans se connecter au Wi-Fi**, lancez un tunnel Cloudflare sur le
PC caisse (internet requis sur le PC) :

1. Double-cliquer **`install-cloudflare-tunnel.bat`** (ou
   `install-cloudflare-tunnel.ps1`). Il télécharge `cloudflared`
   (binaire officiel Cloudflare) dans `tools/`, ouvre un tunnel vers
   `http://127.0.0.1:8000`, capture l'URL publique
   `https://….trycloudflare.com` et l'écrit dans `tunnel-url.txt`.
2. Ouvrir la caisse → **Réglages → Tables & Zones → QR menus** : la
   caisse lit `tunnel-url.txt` (`GET /system/tunnel-url`) et les QR
   utilisent le lien public. On peut aussi coller l'URL à la main
   dans le champ **« Lien public (tunnel) »** de la fenêtre QR
   (mémorisé dans le navigateur, prioritaire sur le fichier).
3. Réimprimer les QR des tables, tester en 4G (Wi-Fi coupé).
4. Arrêter : `install-cloudflare-tunnel.ps1 -Stop`.

**Sécurité** : un tunnel rapide transfère techniquement vers tout le
backend. Le garde-fou `app/tunnel_guard.py` limite les requêtes
venant d'internet (en-têtes Cloudflare) au seul menu client
(`/menu?table=N`, `/client/*`, `/static/*`, `/uploads/*`) ; caisse,
app serveur et API admin répondent **403** depuis internet, et le
WebSocket temps réel est refusé. L'URL publique reste semi-publique :
qui l'a peut voir le menu et passer une commande de table
(limitée en débit par IP + table).

**Limite du tunnel rapide** (sans compte Cloudflare) : l'URL est
aléatoire et **change à chaque redémarrage** de `cloudflared` — il
faut relancer le script puis réimprimer les QR. Pour une URL stable,
créer un tunnel nommé avec un compte Cloudflare + domaine, puis :
`install-cloudflare-tunnel.ps1 -TunnelName cafe-pos -PublicUrl https://menu.example.com`.

## Installation sur un nouveau PC (Windows, sans terminal)

1. Copier ce dossier `cafe-pos-backend` sur le PC caisse
   (Python 3 doit être installé : https://www.python.org/downloads/).
2. **Double-cliquer `Installer-Cafe-POS.bat`** — il crée `.venv`,
   installe les dépendances, demande le code caissier à la première
   installation (données de départ : serveurs, tables, menu, stock),
   crée l'icône **« Cafe POS Caisse »** sur le Bureau et le menu
   Démarrer, active le démarrage automatique à l'ouverture de session,
   démarre le backend et ouvre la caisse. Idempotent, sans admin ;
   une base `cafe_pos.db` existante n'est jamais réinitialisée.
3. Ensuite, au quotidien : **double-cliquer l'icône « Cafe POS
   Caisse »**. Aucun terminal, aucune commande Python : le lanceur
   (`CafePOS-Launcher.pyw`, via `pythonw.exe` — pas de PowerShell
   caché, que certains antivirus bloquent comme du phishing) vérifie
   `http://127.0.0.1:8000/health`, démarre le backend en arrière-plan
   s'il est arrêté, attend qu'il réponde, puis ouvre la caisse en
   fenêtre application (Edge, sinon Chrome, `--app`, plein écran).

La section ci-dessous reste la procédure manuelle équivalente
(développement / dépannage).

## Run on Windows (café PC)

```powershell
cd cafe-pos-backend
py -m venv .venv
.venv\Scripts\Activate.ps1
py -m pip install -r requirements.txt

# Set your own values (placeholders are in .env.example - do not use them as-is)
$env:CAFE_CASHIER_CODE = "your-cashier-code"
$env:CAFE_SECRET_KEY   = "a-long-random-secret"

py seed.py     # 4 waiters, 12 tables, starter menu + stock (idempotent)
py run.py      # serves on http://0.0.0.0:8000  (LAN devices use the PC's IP)
```

Then open the apps (served by the backend itself, vanilla HTML/CSS/JS,
no CDN, no Node — they work offline on the café LAN):

| App | URL |
|---|---|
| Cashier web app (Caisse / Cuisine / Bar / Stock / Rapports / Réglages) | `http://localhost:8000/` (also `/caisse`) |
| Waiter phone app (login, tables, menu, ready, bill) | `http://localhost:8000/serveur` |
| API docs (Swagger) / health | `http://localhost:8000/docs` · `/health` |

**LAN access:** phones/tablets on the same Wi-Fi use the café PC's IP
instead of `localhost`, e.g. the waiter opens
`http://192.168.1.50:8000/serveur` (replace with the PC's actual IP,
shown by `ipconfig`). White design by default, dark-mode toggle on both
apps. The cashier code is asked once; after that Stock, Rapports and
Réglages open freely until the page is reloaded.

On Linux/macOS the same steps with `python3` and `export` instead of `$env:`.

## Business rules implemented

- **Waiter login**: pick name from `GET /waiters` list, then password.
  First login defines the password. Login refused until the cashier starts
  the waiter's shift.
- **Shifts**: cashier starts a waiter with a zone (`salle` / `terrasse`) —
  `POST /shifts/start`. The 2 replacement waiters are started in whichever
  zone they cover. A waiter can only order for tables in his shift zone.
- **Tables**: number + emplacement (`salle`/`terrasse`), free/occupied.
- **Menu**: split by destination — `bar` (barman), `cuisine` (cook),
  `caisse` (served directly). Add/edit/delete from Réglages (cashier session).
- **Stock**: separate from the menu — raw materials/consumables only
  (café, Kleenex, papier hygiénique, eau 33cl, eau 1L...). Quantity remaining,
  low threshold, `level: ok|low` (green/red) + `level_ratio` for the level
  bar, adjustments with movement history.
- **Orders**: waiter sends items; they split into `bar` / `cuisine` / `caisse`
  tickets plus one `serveur` ticket. Every ticket carries **TABLE N°**,
  zone and waiter name (snapshotted). `GET /tickets/{id}/text` renders the
  paper ticket as text. Re-ordering on an occupied table appends to the
  open order with a new round of tickets.
- **Payments**: cashier pays (amount, discount, cash/card), change computed,
  order closed, table freed. A waiter can also take payment for his own
  table's bill from the phone app (discount stays cashier-only).
- **Protection**: Stock, Rapports and Réglages actions require a cashier
  session (`POST /auth/cashier/login` with the cashier code). Viewing or
  changing a waiter password additionally requires the `X-Cashier-Code`
  header. The cashier code is seeded from `CAFE_CASHIER_CODE` and stored
  hashed — it is not in the code.

## API overview

| Area | Endpoints |
|---|---|
| Auth | `POST /auth/waiter/login`, `POST /auth/cashier/login`, `GET /auth/me` |
| Waiters | `GET /waiters` (login list), `POST/PATCH/DELETE /waiters[/{id}]` (cashier), `GET/PUT /waiters/{id}/password` (cashier + code header) |
| Shifts | `GET /shifts/active`, `POST /shifts/start`, `POST /shifts/{id}/end` (cashier) |
| Tables | `GET /tables?zone=`, `POST/PATCH/DELETE /tables[/{id}]` (cashier) |
| Menu | `GET /menu?destination=`, `POST/PATCH/DELETE /menu[/{id}]` (cashier) |
| Stock | `GET /stock`, `GET /stock/low`, `POST/PATCH/DELETE /stock[/{id}]`, `POST /stock/{id}/adjust`, `GET /stock/{id}/movements` (all cashier) |
| Orders | `POST /orders` (waiter), `GET /orders/open`, `GET /orders/{id}`, `POST /orders/{id}/cancel` |
| Tickets | `GET /tickets?kind=&status=`, `GET /tickets/{id}`, `PATCH /tickets/{id}/status`, `POST /tickets/printed`, `GET /tickets/{id}/text` |
| Payments | `POST /payments` (cashier) |
| Printers | `GET/PUT /printers/settings`, `POST /printers/{caisse,cuisine}/test` (cashier) |
| Reports | `GET /reports/daily?day=YYYY-MM-DD` (cashier) |
| Clôture Z | `GET /closures/today`, `POST /closures`, `GET /closures` (cashier) |
| Backup | `GET/POST /system/backup` (cashier) |
| Realtime | `WS /ws?token=...` |

Prices and totals are in MAD.

## Tests

```powershell
py -m pip install pytest httpx   # test-only, not runtime dependencies
py -m pytest tests -q
```

Covers cashier gate, shift + waiter login, zone enforcement, ticket splitting
(bar/cuisine/caisse/serveur) with table number + waiter name, ticket text,
payment closing the table, daily report, password view/change gating,
stock green/red levels and movements, and the WebSocket order event.

## Auto-start, backup, clôture

- **Auto-start (Windows)**: `install-autostart.bat` (double-click) or
  `powershell -ExecutionPolicy Bypass -File .\install-autostart.ps1`
  registers the `CafePOS` scheduled task (backend at every logon via
  `.venv\Scripts\pythonw.exe run.py`, restart on failure, no admin
  needed; Startup-shortcut fallback) and starts it immediately.
  `uninstall-autostart.bat` removes it (`-Stop` also stops the backend).
  Logs: `logs/cafe-pos.log`. A second instance exits cleanly.
- **Automatic backup**: every day the backend writes
  `backups/cafe-pos-YYYY-MM-DD.zip` (consistent SQLite snapshot via the
  online-backup API + product photos), checked on startup and hourly;
  the last 14 are kept (`CAFE_BACKUP_KEEP`, folder `CAFE_BACKUP_DIR`).
  Status + "Sauvegarder maintenant" in Réglages → Imprimantes → Système
  (`GET/POST /system/backup`, cashier only).
- **Clôture de caisse (rapport Z)**: Rapports → "Clôture de caisse" shows
  today's totals (CA, espèces/carte, remises, ticket moyen, unpaid-order
  warning); enter fond de caisse + espèces comptées, the écart is
  computed live, the closure is saved (history under Rapports) and the
  Z ticket prints on the cashier printer. A second closure the same day
  needs explicit confirmation. Endpoints: `GET /closures/today`,
  `POST /closures`, `GET /closures` (cashier only).

## Apps installables (caisse desktop + serveur mobile)

- **Caisse (PC Windows)**: on a fresh PC, double-click
  `Installer-Cafe-POS.bat` (see "Installation sur un nouveau PC"
  above). `install-desktop-app.bat` alone only (re)creates the
  **"Cafe POS Caisse"** Desktop/Start Menu shortcut, which runs
  `CafePOS-Launcher.pyw` with `pythonw.exe` (never hidden
  PowerShell/wscript — some antivirus products flag those as
  phishing and block the icon): it starts the backend
  itself if needed, then opens Edge (fallback Chrome) in `--app`
  mode (own maximized window, no address bar) on
  `http://127.0.0.1:8000/`, with the Café POS icon. Idempotent,
  no admin, no terminal.
- **Serveur (téléphone du serveur)**: connect the phone to the **same
  Wi-Fi** as the café, open Chrome on
  `http://<IP-du-PC-caisse>:8000/serveur` (find the PC's IP with
  `ipconfig` on the cashier PC; a fixed/reserved IP for that PC is
  recommended), then Chrome menu (⋮) → **"Installer l'application"**
  (or "Ajouter à l'écran d'accueil"). The app then launches full-screen
  from its home-screen icon. Same for the caisse page (`/`) if wanted.
  A discreet **"Installer l'app"** button also appears in the header
  when the browser offers installation.
- **PWA / offline**: both pages ship a web manifest
  (`/static/manifest-caisse.webmanifest`,
  `/static/manifest-serveur.webmanifest`), icons
  (`app/static/icons/`, regenerate with `python tools/generate_icons.py`)
  and a service worker (`/sw.js`, source `app/static/sw.js`) caching the
  app shell; API/WebSocket traffic is never cached. If the PC is
  unreachable, an offline page explains to check the PC/Wi-Fi.
  **After changing any static file, bump `CACHE_VERSION` in
  `app/static/sw.js`** so installed apps refresh their shell.
  Note: browsers may refuse PWA install/service workers on plain
  `http://` LAN addresses (secure-context rule; `127.0.0.1` is exempt) —
  the desktop shortcut above is the primary route for the caisse, and
  "Ajouter à l'écran d'accueil" generally still works on phones.

## Next steps (not in this foundation)

- ESC/POS auto-printing is implemented (`app/printing.py`): on order send
  the cuisine ticket prints on the kitchen printer and the bar ticket on
  the cashier printer; the payment receipt prints on the cashier printer
  on Encaisser (no client bill at order time). Configure both printers
  (Windows name or network IP:9100) in Réglages → Imprimantes; unconfigured
  printers are skipped and the browser-dialog billets remain as fallback.
- Alembic migrations once the schema stabilises (currently `create_all`).
- HTTPS/reverse proxy if ever exposed beyond LAN.
