"""Regression: deleting a waiter must never 500 (shifts/orders FK NOT NULL).

- Waiter with shifts but no orders -> hard delete (shifts removed first).
- Waiter with orders -> soft delete (active=False): gone from login list /
  roster / Réglages, cannot log in or start a shift, open shift ended,
  but name + totals preserved in reports and on the order.
"""


def _create_waiter(client, cashier_headers, name):
    resp = client.post("/waiters", headers=cashier_headers, json={"name": name})
    assert resp.status_code == 201, resp.text
    return resp.json()


def _start_shift_and_login(client, cashier_headers, waiter, zone="salle"):
    resp = client.post("/shifts/start", headers=cashier_headers,
                       json={"waiter_id": waiter["id"], "zone": zone})
    assert resp.status_code == 201, resp.text
    resp = client.post("/auth/waiter/login",
                       json={"waiter_id": waiter["id"], "password": "pw-del"})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['token']}"}


def test_delete_waiter_with_shift_no_orders(client, cashier_headers):
    waiter = _create_waiter(client, cashier_headers, "Suppr Shift")
    _start_shift_and_login(client, cashier_headers, waiter)

    resp = client.delete(f"/waiters/{waiter['id']}", headers=cashier_headers)
    assert resp.status_code == 204, resp.text

    assert waiter["id"] not in [w["id"] for w in client.get("/waiters").json()]
    active = client.get("/shifts/active", headers=cashier_headers).json()
    assert waiter["id"] not in [s["waiter_id"] for s in active]
    # Hard-deleted: the same name can be created again from scratch.
    again = _create_waiter(client, cashier_headers, "Suppr Shift")
    assert again["active"] is True and again["has_password"] is False
    resp = client.delete(f"/waiters/{again['id']}", headers=cashier_headers)
    assert resp.status_code == 204, resp.text


def test_delete_waiter_with_order_and_payment_keeps_history(
        client, cashier_headers):
    waiter = _create_waiter(client, cashier_headers, "Suppr Historique")
    waiter_headers = _start_shift_and_login(client, cashier_headers, waiter)

    tables = client.get("/tables", headers=waiter_headers).json()
    salle = next(t for t in tables if t["zone"] == "salle")
    menu = client.get("/menu", headers=waiter_headers).json()
    espresso = next(m for m in menu if m["name"] == "Espresso")
    resp = client.post("/orders", headers=waiter_headers, json={
        "table_id": salle["id"],
        "items": [{"menu_item_id": espresso["id"], "quantity": 2}],
    })
    assert resp.status_code == 201, resp.text
    order = resp.json()
    assert order["total"] == 24
    resp = client.post("/payments", headers=cashier_headers,
                       json={"order_id": order["id"], "amount": 24})
    assert resp.status_code == 201, resp.text

    resp = client.delete(f"/waiters/{waiter['id']}", headers=cashier_headers)
    assert resp.status_code == 204, resp.text

    # Gone from every list, cannot log in or be put back on shift.
    assert waiter["id"] not in [w["id"] for w in client.get("/waiters").json()]
    assert client.post(
        "/auth/waiter/login",
        json={"waiter_id": waiter["id"], "password": "pw-del"},
    ).status_code == 404
    assert client.post(
        "/shifts/start", headers=cashier_headers,
        json={"waiter_id": waiter["id"], "zone": "salle"},
    ).status_code == 404
    active = client.get("/shifts/active", headers=cashier_headers).json()
    assert waiter["id"] not in [s["waiter_id"] for s in active]

    # History preserved: order keeps his name, report keeps name + total.
    saved = client.get(f"/orders/{order['id']}",
                       headers=cashier_headers).json()
    assert saved["waiter_name"] == "Suppr Historique"
    assert saved["total"] == 24
    report = client.get("/reports/daily", headers=cashier_headers).json()
    assert report["per_waiter"]["Suppr Historique"] == {
        "orders": 1, "revenue": 24}

    # Re-adding the same name reactivates him instead of a 409 clash.
    again = _create_waiter(client, cashier_headers, "Suppr Historique")
    assert again["id"] == waiter["id"] and again["active"] is True
    assert again["id"] in [w["id"] for w in client.get("/waiters").json()]
    # Clean up for other tests sharing the session DB.
    resp = client.delete(f"/waiters/{again['id']}", headers=cashier_headers)
    assert resp.status_code == 204, resp.text
