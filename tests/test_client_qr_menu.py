"""Client QR menu: public menu + ordering from the table.

- GET /client/menu?table=N returns the same menu as the caisse.
- POST /client/orders splits bar/cuisine tickets, occupies the table,
  shows in the caisse open orders with source=client_qr, and assigns
  the waiter in service in the table's zone.
- Invalid table / item / quantity are rejected.
- QR SVG endpoint returns a real QR image; qr_matrix decodes (checked
  against module structure here, decoded externally during dev).
"""
from app.qr import qr_matrix, qr_svg


def _make_table(client, cashier_headers, number, zone="terrasse"):
    resp = client.post("/tables", headers=cashier_headers,
                       json={"number": number, "zone": zone, "capacity": 4})
    assert resp.status_code == 201, resp.text
    return resp.json()


def _menu_by_name(client, cashier_headers):
    menu = client.get("/menu", headers=cashier_headers).json()
    return {m["name"]: m for m in menu}


def test_client_menu_and_order_flow(client, cashier_headers):
    table = _make_table(client, cashier_headers, 91, "terrasse")
    menu = _menu_by_name(client, cashier_headers)

    # Waiter in service in terrasse gets the client order.
    waiter = client.post("/waiters", headers=cashier_headers,
                         json={"name": "QR Terrasse"}).json()
    resp = client.post("/shifts/start", headers=cashier_headers,
                       json={"waiter_id": waiter["id"], "zone": "terrasse"})
    assert resp.status_code == 201, resp.text

    # Public menu: no auth, same items/prices/destinations as the caisse.
    resp = client.get("/client/menu", params={"table": 91})
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["table_number"] == 91 and data["zone"] == "terrasse"
    assert data["addition"] is None
    names = {m["name"] for m in data["menu"]}
    assert {"Espresso", "Panini poulet", "Eau 33cl"} <= names

    # Client orders bar + cuisine items with an order note.
    resp = client.post("/client/orders", json={
        "table": 91, "note": "sans sucre",
        "items": [
            {"menu_item_id": menu["Espresso"]["id"], "quantity": 2},
            {"menu_item_id": menu["Panini poulet"]["id"], "quantity": 1},
        ],
    })
    assert resp.status_code == 201, resp.text
    addition = resp.json()
    assert addition["total"] == 52  # 2x12 + 28
    assert addition["source"] == "client_qr"
    assert addition["preparation"] == "en_preparation"
    assert all("sans sucre" in (i["note"] or "") for i in addition["items"])

    # Caisse sees it in Commande (open orders), flagged client_qr,
    # assigned to the terrasse waiter; table is occupied.
    open_orders = client.get("/orders/open", headers=cashier_headers).json()
    order = next(o for o in open_orders if o["id"] == addition["order_id"])
    assert order["source"] == "client_qr"
    assert order["waiter_name"] == "QR Terrasse"
    kinds = {t["kind"] for t in order["tickets"]}
    assert kinds == {"bar", "cuisine", "serveur"}
    tables = client.get("/tables", headers=cashier_headers).json()
    assert next(t for t in tables if t["id"] == table["id"])["status"] == "occupied"

    # Client sees the current addition on the menu page data.
    data = client.get("/client/menu", params={"table": 91}).json()
    assert data["addition"]["total"] == 52
    assert len(data["addition"]["items"]) == 2

    # Second client round appends to the same addition.
    resp = client.post("/client/orders", json={
        "table": 91,
        "items": [{"menu_item_id": menu["Eau 33cl"]["id"], "quantity": 1}],
    })
    assert resp.status_code == 201, resp.text
    assert resp.json()["order_id"] == addition["order_id"]
    assert resp.json()["total"] == 57

    # Status polling: mark bar+cuisine tickets of latest round ready.
    order = client.get(f"/orders/{addition['order_id']}",
                       headers=cashier_headers).json()
    for ticket in order["tickets"]:
        if ticket["kind"] in ("bar", "cuisine"):
            resp = client.patch(f"/tickets/{ticket['id']}/status",
                                headers=cashier_headers,
                                json={"status": "ready"})
            assert resp.status_code == 200, resp.text
    resp = client.get(f"/client/orders/{addition['order_id']}",
                      params={"table": 91})
    assert resp.status_code == 200, resp.text
    assert resp.json()["preparation"] == "pret"

    # Pay at the caisse: addition closes for the client too.
    resp = client.post("/payments", headers=cashier_headers,
                       json={"order_id": addition["order_id"], "amount": 57})
    assert resp.status_code == 201, resp.text
    resp = client.get(f"/client/orders/{addition['order_id']}",
                      params={"table": 91})
    assert resp.json()["preparation"] == "payee"
    data = client.get("/client/menu", params={"table": 91}).json()
    assert data["addition"] is None


def test_client_order_without_zone_waiter_still_accepted(
        client, cashier_headers):
    _make_table(client, cashier_headers, 92, "salle")
    menu = _menu_by_name(client, cashier_headers)
    resp = client.post("/client/orders", json={
        "table": 92,
        "items": [{"menu_item_id": menu["Espresso"]["id"], "quantity": 1}],
    })
    assert resp.status_code == 201, resp.text
    assert resp.json()["total"] == 12


def test_client_menu_rejects_invalid(client, cashier_headers):
    menu = _menu_by_name(client, cashier_headers)
    espresso = menu["Espresso"]["id"]
    assert client.get("/client/menu", params={"table": 999}).status_code == 404
    assert client.post("/client/orders", json={
        "table": 999,
        "items": [{"menu_item_id": espresso, "quantity": 1}],
    }).status_code == 404
    assert client.post("/client/orders", json={
        "table": 92,
        "items": [{"menu_item_id": 999999, "quantity": 1}],
    }).status_code == 404
    assert client.post("/client/orders", json={
        "table": 92,
        "items": [{"menu_item_id": espresso, "quantity": 0}],
    }).status_code == 422
    assert client.post("/client/orders", json={
        "table": 92,
        "items": [{"menu_item_id": espresso, "quantity": 21}],
    }).status_code == 422
    assert client.post("/client/orders", json={
        "table": 92, "items": [],
    }).status_code == 422
    # Order status of another table is not visible.
    assert client.get("/client/orders/1",
                      params={"table": 92}).status_code == 404


def test_menu_page_vs_menu_api(client, cashier_headers):
    # QR target page is public HTML...
    resp = client.get("/menu", params={"table": 91})
    assert resp.status_code == 200, resp.text
    assert "text/html" in resp.headers["content-type"]
    assert "menu.js" in resp.text
    # ...while plain /menu stays the authenticated items API.
    assert client.get("/menu").status_code == 401
    resp = client.get("/menu", headers=cashier_headers)
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


def test_qr_svg_endpoint_and_matrix(client):
    url = "http://192.168.1.12:8000/menu?table=91"
    resp = client.get("/client/qr.svg", params={"url": url})
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"].startswith("image/svg+xml")
    assert "<svg" in resp.text and "<path" in resp.text

    grid = qr_matrix(url)
    assert len(grid) == 29  # version 3 for a 37-char URL
    # Finder patterns in the three corners.
    assert grid[0][:7] == [True] * 7
    assert grid[0][-7:] == [True] * 7
    assert grid[-1][:7] == [True] * 7
    assert qr_svg(url).startswith("<svg")
