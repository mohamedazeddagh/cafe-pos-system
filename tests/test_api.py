from tests.conftest import CASHIER_CODE


def _waiter_token(client, cashier_headers):
    waiters = client.get("/waiters").json()
    assert len(waiters) == 4
    waiter = waiters[0]
    # Cannot log in before the cashier starts his shift.
    resp = client.post("/auth/waiter/login",
                       json={"waiter_id": waiter["id"], "password": "pw-test"})
    assert resp.status_code == 403
    resp = client.post("/shifts/start", headers=cashier_headers,
                       json={"waiter_id": waiter["id"], "zone": "terrasse"})
    assert resp.status_code == 201, resp.text
    # First login defines the password.
    resp = client.post("/auth/waiter/login",
                       json={"waiter_id": waiter["id"], "password": "pw-test"})
    assert resp.status_code == 200, resp.text
    return waiter, {"Authorization": f"Bearer {resp.json()['token']}"}


def test_health_and_cashier_gate(client, cashier_headers):
    assert client.get("/health").json()["ok"] is True
    assert client.post("/auth/cashier/login", json={"code": "wrong"}).status_code == 401
    # Stock / Rapports require a cashier session.
    assert client.get("/stock").status_code == 401
    assert client.get("/reports/daily").status_code == 401
    assert client.get("/stock", headers=cashier_headers).status_code == 200


def test_full_order_flow(client, cashier_headers):
    waiter, waiter_headers = _waiter_token(client, cashier_headers)
    # Wrong password rejected.
    assert client.post(
        "/auth/waiter/login",
        json={"waiter_id": waiter["id"], "password": "nope"},
    ).status_code == 401
    # Waiter token cannot open Stock.
    assert client.get("/stock", headers=waiter_headers).status_code == 403

    tables = client.get("/tables", headers=waiter_headers).json()
    terrasse = next(t for t in tables if t["zone"] == "terrasse")
    salle = next(t for t in tables if t["zone"] == "salle")
    menu = client.get("/menu", headers=waiter_headers).json()
    # Menu stations are Barman / Cuisinier only (no Caisse section);
    # the water that used to be "caisse" now belongs to the barman.
    assert {m["destination"] for m in menu} == {"bar", "cuisine"}
    by_name = {m["name"]: m for m in menu}
    by_dest = {"bar": by_name["Espresso"], "cuisine": by_name["Panini poulet"],
               "eau": by_name["Eau 33cl"]}
    assert by_dest["eau"]["destination"] == "bar"

    # Table outside his zone is refused.
    resp = client.post("/orders", headers=waiter_headers, json={
        "table_id": salle["id"],
        "items": [{"menu_item_id": by_dest["bar"]["id"], "quantity": 1}],
    })
    assert resp.status_code == 403

    resp = client.post("/orders", headers=waiter_headers, json={
        "table_id": terrasse["id"],
        "items": [
            {"menu_item_id": by_dest["bar"]["id"], "quantity": 2, "note": "Sans sucre"},
            {"menu_item_id": by_dest["cuisine"]["id"], "quantity": 1},
            {"menu_item_id": by_dest["eau"]["id"], "quantity": 1},
        ],
    })
    assert resp.status_code == 201, resp.text
    order = resp.json()
    assert order["total"] == 2 * 12 + 28 + 5
    kinds = {t["kind"] for t in order["tickets"]}
    assert kinds == {"serveur", "bar", "cuisine"}
    for ticket in order["tickets"]:
        assert ticket["order_status"] == "open"
        assert ticket["table_number"] == terrasse["number"]
        assert ticket["zone"] == "terrasse"
        assert ticket["waiter_name"] == waiter["name"]
    bar_ticket = next(t for t in order["tickets"] if t["kind"] == "bar")
    assert [i["name"] for i in bar_ticket["items"]] == ["Espresso", "Eau 33cl"]

    text = client.get(f"/tickets/{bar_ticket['id']}/text",
                      headers=cashier_headers).json()["text"]
    assert f"TABLE N° {terrasse['number']}" in text
    assert waiter["name"] in text

    # Kitchen/bar marks ready.
    resp = client.patch(f"/tickets/{bar_ticket['id']}/status",
                        headers=cashier_headers, json={"status": "ready"})
    assert resp.json()["status"] == "ready"
    assert resp.json()["ready_at"]

    # Occupied table card data: real total, start time, ready-ticket count.
    tables = client.get("/tables", headers=waiter_headers).json()
    occ = next(t for t in tables if t["id"] == terrasse["id"])
    assert occ["status"] == "occupied"
    assert occ["open_order_total"] == order["total"]
    assert occ["open_order_created_at"]
    assert occ["ready_tickets"] == 1
    free = next(t for t in tables if t["id"] == salle["id"])
    assert free["open_order_total"] is None and free["ready_tickets"] == 0

    # Payment: insufficient, then ok -> table freed.
    resp = client.post("/payments", headers=cashier_headers,
                       json={"order_id": order["id"], "amount": 10})
    assert resp.status_code == 400
    resp = client.post("/payments", headers=cashier_headers,
                       json={"order_id": order["id"], "amount": 100})
    assert resp.status_code == 201, resp.text
    assert resp.json()["change_given"] == 100 - order["total"]
    tables = client.get("/tables", headers=cashier_headers).json()
    assert next(t for t in tables if t["id"] == terrasse["id"])["status"] == "free"
    # Paid order leaves /orders/open; its tickets now report order_status=paid
    # (caisse: Commande = open only, Derniers tickets = paid only).
    open_ids = [o["id"] for o in
                client.get("/orders/open", headers=cashier_headers).json()]
    assert order["id"] not in open_ids
    paid_tickets = [t for t in
                    client.get("/tickets", headers=cashier_headers).json()
                    if t["order_id"] == order["id"]]
    assert paid_tickets and all(t["order_status"] == "paid" for t in paid_tickets)
    # Paid order carries its payment so the receipt can be reprinted/downloaded.
    paid_order = client.get(f"/orders/{order['id']}",
                            headers=cashier_headers).json()
    assert paid_order["paid_at"]
    assert paid_order["payment"]["amount"] == 100
    assert paid_order["payment"]["method"] == "cash"
    assert paid_order["payment"]["change_given"] == 100 - order["total"]

    report = client.get("/reports/daily", headers=cashier_headers).json()
    assert report["orders_paid"] == 1
    assert report["revenue"] == order["total"]
    assert report["per_waiter"][waiter["name"]]["orders"] == 1
    assert report["top_products"]
    assert all("revenue" in p for p in report["top_products"])
    assert sum(p["revenue"] for p in report["top_products"]) == order["total"]
    # Analytics: hourly series + categories (test menu has no category,
    # so the honest fallback is the preparation destination).
    assert report["period"]["days"] == 1
    assert report["series_granularity"] == "hour"
    assert len(report["series"]) == 24
    assert sum(s["revenue"] for s in report["series"]) == order["total"]
    assert sum(s["orders"] for s in report["series"]) == 1
    assert {c["name"] for c in report["categories"]} == {
        "Barman", "Cuisinier"}
    assert sum(c["revenue"] for c in report["categories"]) == order["total"]
    assert report["previous"]["revenue"] == 0
    for days in (7, 30):
        ranged = client.get(f"/reports/daily?days={days}",
                            headers=cashier_headers).json()
        assert ranged["period"]["days"] == days
        assert ranged["series_granularity"] == "day"
        assert len(ranged["series"]) == days
        assert sum(s["revenue"] for s in ranged["series"]) == order["total"]
        assert ranged["revenue"] == order["total"]
        assert ranged["previous"]["orders_paid"] == 0


def test_waiter_password_view_and_change(client, cashier_headers):
    waiter = client.get("/waiters").json()[0]
    # Viewing requires re-entering the cashier code.
    assert client.get(f"/waiters/{waiter['id']}/password",
                      headers=cashier_headers).status_code == 403
    resp = client.get(f"/waiters/{waiter['id']}/password",
                      headers={**cashier_headers, "X-Cashier-Code": CASHIER_CODE})
    assert resp.json()["password"] == "pw-test"
    resp = client.put(f"/waiters/{waiter['id']}/password",
                      headers={**cashier_headers, "X-Cashier-Code": CASHIER_CODE},
                      json={"password": "new-pw"})
    assert resp.status_code == 200
    assert client.post("/auth/waiter/login",
                       json={"waiter_id": waiter["id"],
                             "password": "new-pw"}).status_code == 200


def test_stock_levels_and_adjust(client, cashier_headers):
    stock = client.get("/stock", headers=cashier_headers).json()
    cafe = next(s for s in stock if s["name"] == "Café")
    assert cafe["level"] == "ok"  # green
    resp = client.post(f"/stock/{cafe['id']}/adjust", headers=cashier_headers,
                       json={"delta": -4.5, "reason": "Consommation"})
    assert resp.json()["quantity"] == 0.5
    assert resp.json()["level"] == "low"  # red
    assert client.get("/stock/low", headers=cashier_headers).json()
    moves = client.get(f"/stock/{cafe['id']}/movements",
                       headers=cashier_headers).json()
    assert moves[0]["delta"] == -4.5


def test_websocket_receives_order_event(client, cashier_headers):
    waiter = client.get("/waiters").json()[0]
    token = client.post("/auth/waiter/login",
                        json={"waiter_id": waiter["id"],
                              "password": "new-pw"}).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    tables = client.get("/tables", headers=headers).json()
    terrasse = next(t for t in tables if t["zone"] == "terrasse")
    menu = client.get("/menu", headers=headers).json()
    with client.websocket_connect(f"/ws?token={token}") as ws:
        resp = client.post("/orders", headers=headers, json={
            "table_id": terrasse["id"],
            "items": [{"menu_item_id": menu[0]["id"], "quantity": 1}],
        })
        assert resp.status_code == 201, resp.text
        event = ws.receive_json()
        assert event["type"] == "order_created"
        assert event["payload"]["table_number"] == terrasse["number"]


def test_frontend_pages_served(client):
    for path, marker in [("/", "Serveurs en service"),
                         ("/caisse", "Réglages"),
                         ("/serveur", "Connexion serveur")]:
        resp = client.get(path)
        assert resp.status_code == 200, path
        assert marker in resp.text
    # No CDN / external assets: works offline on the LAN.
    assert "http://" not in client.get("/").text.replace("http://127.0.0.1", "")
    assert client.get("/static/caisse.js").status_code == 200
    assert client.get("/static/serveur.js").status_code == 200
    # Waiter never encaisses: no payment button/flow, just paid status.
    serveur_js = client.get("/static/serveur.js").text
    assert "Encaisser" not in serveur_js and "/payments" not in serveur_js
    assert "Non payée" in serveur_js and "Payée" in serveur_js
    assert client.get("/static/style.css").status_code == 200


def test_waiter_cannot_pay_cashier_can(client, cashier_headers):
    waiter = client.get("/waiters").json()[0]
    token = client.post("/auth/waiter/login",
                        json={"waiter_id": waiter["id"],
                              "password": "new-pw"}).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    open_orders = client.get("/orders/open", headers=headers).json()
    assert open_orders, "websocket test left an open order"
    order = open_orders[0]
    # Only the cashier encaisses: waiter token is refused, bill stays open.
    for body in ({"order_id": order["id"], "amount": 100, "discount": 5},
                 {"order_id": order["id"], "amount": 100}):
        resp = client.post("/payments", headers=headers, json=body)
        assert resp.status_code == 403, resp.text
    assert order["id"] in [o["id"] for o in
                           client.get("/orders/open", headers=headers).json()]
    resp = client.post("/payments", headers=cashier_headers,
                       json={"order_id": order["id"], "amount": 100})
    assert resp.status_code == 201, resp.text
    assert resp.json()["change_given"] == 100 - order["total"]


def test_tickets_printed_stamp(client, cashier_headers):
    tickets = client.get("/tickets", headers=cashier_headers).json()
    assert tickets, "earlier tests created tickets"
    ids = [t["id"] for t in tickets[:2]]
    resp = client.post("/tickets/printed", headers=cashier_headers,
                       json={"ticket_ids": ids})
    assert resp.status_code == 200, resp.text
    assert all(t["printed_at"] for t in resp.json())
    # Persisted: a fresh list shows the stamp (button becomes Réimprimer).
    again = {t["id"]: t for t in client.get("/tickets", headers=cashier_headers).json()}
    assert all(again[i]["printed_at"] for i in ids)
    assert client.post("/tickets/printed", headers=cashier_headers,
                       json={"ticket_ids": [999999]}).status_code == 404
    # No new-order print banner; per-ticket print + print-only billets area stay.
    page = client.get("/").text
    assert 'id="print-alerts"' not in page and 'id="print-area"' in page
    js = client.get("/static/caisse.js").text
    assert "Imprimer les billets" not in js and "data-print-ticket" in js


def test_waiter_profile_no_self_password_change(client):
    waiter = client.get("/waiters").json()[0]
    token = client.post("/auth/waiter/login",
                        json={"waiter_id": waiter["id"],
                              "password": "new-pw"}).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    profile = client.get("/auth/waiter/profile", headers=headers)
    assert profile.status_code == 200, profile.text
    data = profile.json()
    assert data["name"] == waiter["name"]
    assert data["zone"] == "terrasse"
    assert data["shift_started_at"]
    assert "tables_active" not in data and "tables_total" not in data
    assert data["orders_taken"] >= 2  # earlier order-flow tests
    assert client.get("/auth/waiter/profile").status_code == 401
    # Only the cashier may change a waiter password: no self-service endpoint.
    resp = client.post("/auth/waiter/password", headers=headers, json={
        "current_password": "new-pw", "new_password": "self-pw"})
    assert resp.status_code == 404
    assert client.post("/auth/waiter/login",
                       json={"waiter_id": waiter["id"],
                             "password": "new-pw"}).status_code == 200


def test_menu_has_no_caisse_station(client, cashier_headers):
    # Create/update with the legacy "caisse" destination is normalized
    # to the barman (menu stations: Barman / Cuisinier only).
    resp = client.post("/menu", headers=cashier_headers, json={
        "name": "Soda test", "price": 10, "destination": "caisse"})
    assert resp.status_code == 201, resp.text
    item = resp.json()
    assert item["destination"] == "bar"
    resp = client.patch(f"/menu/{item['id']}", headers=cashier_headers,
                        json={"destination": "caisse"})
    assert resp.json()["destination"] == "bar"
    assert client.delete(f"/menu/{item['id']}",
                         headers=cashier_headers).status_code == 204

    # Startup migration moves pre-existing caisse products to the barman
    # instead of making them vanish from the menu.
    from app.db import SessionLocal, ensure_schema_columns
    from app.models import Destination, MenuItem
    db = SessionLocal()
    legacy = MenuItem(name="Eau legacy", price=5,
                      destination=Destination.caisse)
    db.add(legacy)
    db.commit()
    legacy_id = legacy.id
    db.close()
    ensure_schema_columns()
    menu = client.get("/menu", headers=cashier_headers).json()
    assert all(m["destination"] in {"bar", "cuisine"} for m in menu)
    assert next(m for m in menu if m["id"] == legacy_id)["destination"] == "bar"
    assert client.delete(f"/menu/{legacy_id}",
                         headers=cashier_headers).status_code == 204


# Minimal valid 1x1 PNG.
_PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000a49444154789c6360000000020001e221bc33000000"
    "0049454e44ae426082")


def test_product_photo_upload_replace_remove(client, cashier_headers):
    from app.uploads import PRODUCTS_DIR

    item = client.post("/menu", headers=cashier_headers, json={
        "name": "Photo test", "price": 9, "destination": "bar"}).json()
    url = f"/menu/{item['id']}/photo"
    assert item["photo_url"] is None

    # Cashier auth required.
    assert client.post(url, content=_PNG,
                       headers={"Content-Type": "image/png"}).status_code == 401

    # Invalid type / fake image rejected.
    assert client.post(url, content=b"not an image", headers={
        **cashier_headers, "Content-Type": "text/plain"}).status_code == 415
    assert client.post(url, content=b"not a png", headers={
        **cashier_headers, "Content-Type": "image/png"}).status_code == 422

    # Valid upload stored, photo_url returned, file served offline.
    resp = client.post(url, content=_PNG, headers={
        **cashier_headers, "Content-Type": "image/png"})
    assert resp.status_code == 200, resp.text
    photo_url = resp.json()["photo_url"]
    assert photo_url.startswith("/uploads/products/")
    served = client.get(photo_url)
    assert served.status_code == 200 and served.content == _PNG
    first_file = PRODUCTS_DIR / photo_url.rsplit("/", 1)[1]
    assert first_file.exists()
    menu = client.get("/menu", headers=cashier_headers).json()
    assert next(m for m in menu
                if m["id"] == item["id"])["photo_url"] == photo_url

    # Replace deletes the old file.
    resp = client.post(url, content=_PNG, headers={
        **cashier_headers, "Content-Type": "image/png"})
    new_url = resp.json()["photo_url"]
    assert new_url != photo_url and not first_file.exists()

    # Remove clears photo_url and deletes the file.
    resp = client.delete(url, headers=cashier_headers)
    assert resp.status_code == 200 and resp.json()["photo_url"] is None
    assert not (PRODUCTS_DIR / new_url.rsplit("/", 1)[1]).exists()
    assert client.get(new_url).status_code == 404

    # PATCH photo_url=null also removes the stored file.
    photo_url = client.post(url, content=_PNG, headers={
        **cashier_headers, "Content-Type": "image/png"}).json()["photo_url"]
    resp = client.patch(f"/menu/{item['id']}", headers=cashier_headers,
                        json={"photo_url": None})
    assert resp.json()["photo_url"] is None
    assert not (PRODUCTS_DIR / photo_url.rsplit("/", 1)[1]).exists()

    assert client.delete(f"/menu/{item['id']}",
                         headers=cashier_headers).status_code == 204
