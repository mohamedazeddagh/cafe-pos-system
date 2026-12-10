import threading
import time

import pytest

from app import printing


def _wait_for(predicate, timeout=3.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


@pytest.fixture()
def sent(monkeypatch):
    """Mock transport: records (target, data) instead of printing."""
    calls = []
    lock = threading.Lock()

    def fake_send(target, data):
        with lock:
            calls.append((target, data))

    monkeypatch.setattr(printing, "send_raw", fake_send)
    return calls


def _configure(client, cashier_headers, auto=True, caisse=True, cuisine=True):
    body = {
        "auto_print_enabled": auto,
        "caisse": ({"type": "network", "target": "192.168.1.50", "port": 9100}
                   if caisse else {"type": None, "target": None, "port": 9100}),
        "cuisine": ({"type": "windows", "target": "EPSON Cuisine", "port": 9100}
                    if cuisine else {"type": None, "target": None, "port": 9100}),
    }
    resp = client.put("/printers/settings", headers=cashier_headers, json=body)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _waiter_headers(client, cashier_headers):
    waiter = client.post("/waiters", headers=cashier_headers,
                         json={"name": "Serveur Print"}).json()
    resp = client.post("/shifts/start", headers=cashier_headers,
                       json={"waiter_id": waiter["id"], "zone": "terrasse"})
    assert resp.status_code == 201, resp.text
    token = client.post("/auth/waiter/login",
                        json={"waiter_id": waiter["id"],
                              "password": "pw-print"}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="module")
def print_waiter(client, cashier_headers):
    return _waiter_headers(client, cashier_headers)


def _order(client, headers, names_quantities):
    tables = client.get("/tables", headers=headers).json()
    terrasse = next(t for t in tables if t["zone"] == "terrasse")
    menu = {m["name"]: m for m in client.get("/menu", headers=headers).json()}
    resp = client.post("/orders", headers=headers, json={
        "table_id": terrasse["id"],
        "items": [{"menu_item_id": menu[name]["id"], "quantity": qty}
                  for name, qty in names_quantities],
    })
    assert resp.status_code == 201, resp.text
    return resp.json()


def _pay(client, cashier_headers, order):
    resp = client.post("/payments", headers=cashier_headers,
                       json={"order_id": order["id"], "amount": 100})
    assert resp.status_code == 201, resp.text
    return resp.json()


def _text(data: bytes) -> str:
    return data.decode("cp1252", errors="replace")


def test_printer_settings_auth_and_validation(client, cashier_headers):
    assert client.get("/printers/settings").status_code == 401
    assert client.put("/printers/settings", json={}).status_code == 401
    settings = _configure(client, cashier_headers)
    assert settings["auto_print_enabled"] is True
    assert settings["caisse"] == {
        "type": "network", "target": "192.168.1.50", "port": 9100}
    assert settings["cuisine"]["type"] == "windows"
    got = client.get("/printers/settings", headers=cashier_headers).json()
    assert got == settings
    # Type without a name/IP is rejected.
    resp = client.put("/printers/settings", headers=cashier_headers, json={
        "auto_print_enabled": True,
        "caisse": {"type": "network", "target": "  ", "port": 9100},
        "cuisine": {"type": None, "target": None, "port": 9100},
    })
    assert resp.status_code == 422


def test_order_routes_cuisine_to_kitchen_bar_to_cashier_no_client_bill(
        client, cashier_headers, print_waiter, sent):
    _configure(client, cashier_headers)
    order = _order(client, print_waiter,
                   [("Espresso", 2), ("Panini poulet", 1)])
    assert _wait_for(lambda: len(sent) == 2), sent
    time.sleep(0.2)  # nothing else (no client/serveur bill at order time)
    assert len(sent) == 2

    (cuisine_target, cuisine_data), (caisse_target, bar_data) = sent
    assert cuisine_target.target == "EPSON Cuisine"
    assert "CUISINE" in _text(cuisine_data)
    assert "1 x Panini poulet" in _text(cuisine_data)
    assert "Espresso" not in _text(cuisine_data)
    assert "TABLE N° 7" in _text(cuisine_data)

    assert caisse_target.target == "192.168.1.50"
    assert caisse_target.port == 9100
    assert "BAR" in _text(bar_data)
    assert "2 x Espresso" in _text(bar_data)
    assert "Panini" not in _text(bar_data)
    assert "CLIENT" not in _text(bar_data)
    assert "TOTAL" not in _text(bar_data)

    # printed_at stamped on success for bar/cuisine, not for serveur bill.
    def stamped():
        tickets = {t["kind"]: t for t in client.get(
            f"/orders/{order['id']}", headers=cashier_headers).json()["tickets"]}
        return (tickets["bar"]["printed_at"] and tickets["cuisine"]["printed_at"]
                and tickets["serveur"]["printed_at"] is None)
    assert _wait_for(stamped)

    # Payment: receipt (all items + total) on the cashier printer only.
    sent.clear()
    _pay(client, cashier_headers, order)
    assert _wait_for(lambda: len(sent) == 1), sent
    target, receipt = sent[0]
    assert target.target == "192.168.1.50"
    text = _text(receipt)
    assert "Ticket de caisse" in text
    assert "2 x Espresso" in text and "1 x Panini poulet" in text
    assert "TOTAL PAYÉ" in text and "52.00 DH" in text
    assert "Espèces" in text


def test_bar_only_order_prints_no_cuisine(
        client, cashier_headers, print_waiter, sent):
    _configure(client, cashier_headers)
    order = _order(client, print_waiter, [("Espresso", 1)])
    assert _wait_for(lambda: len(sent) == 1), sent
    time.sleep(0.2)
    assert len(sent) == 1
    assert sent[0][0].target == "192.168.1.50"  # cashier printer
    assert "BAR" in _text(sent[0][1])
    _pay(client, cashier_headers, order)


def test_disabled_or_unconfigured_prints_nothing(
        client, cashier_headers, print_waiter, sent):
    _configure(client, cashier_headers, auto=False)
    order = _order(client, print_waiter,
                   [("Espresso", 1), ("Panini poulet", 1)])
    _pay(client, cashier_headers, order)
    time.sleep(0.3)
    assert sent == []

    _configure(client, cashier_headers, auto=True, caisse=False, cuisine=False)
    order = _order(client, print_waiter,
                   [("Espresso", 1), ("Panini poulet", 1)])
    _pay(client, cashier_headers, order)
    time.sleep(0.3)
    assert sent == []


def test_print_failure_does_not_break_order(
        client, cashier_headers, print_waiter, monkeypatch):
    _configure(client, cashier_headers)
    attempted = threading.Event()

    def failing_send(target, data):
        attempted.set()
        raise printing.PrinterError("Imprimante injoignable (test)")

    monkeypatch.setattr(printing, "send_raw", failing_send)
    order = _order(client, print_waiter,
                   [("Espresso", 1), ("Panini poulet", 1)])
    assert attempted.wait(3)
    time.sleep(0.2)
    tickets = client.get(f"/orders/{order['id']}",
                         headers=cashier_headers).json()["tickets"]
    assert all(t["printed_at"] is None for t in tickets)
    # Payment still works (receipt print fails silently in background).
    _pay(client, cashier_headers, order)


def test_test_print_endpoint(client, cashier_headers, sent, monkeypatch):
    _configure(client, cashier_headers, caisse=False, cuisine=False)
    resp = client.post("/printers/caisse/test", headers=cashier_headers)
    assert resp.status_code == 400
    assert client.post("/printers/bar/test",
                       headers=cashier_headers).status_code == 404

    _configure(client, cashier_headers)
    resp = client.post("/printers/cuisine/test", headers=cashier_headers)
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"ok": True, "printer": "cuisine"}
    assert sent and sent[-1][0].target == "EPSON Cuisine"
    assert "TEST CUISINE" in _text(sent[-1][1])

    def failing_send(target, data):
        raise printing.PrinterError("Imprimante injoignable (test)")

    monkeypatch.setattr(printing, "send_raw", failing_send)
    resp = client.post("/printers/caisse/test", headers=cashier_headers)
    assert resp.status_code == 502
    assert "injoignable" in resp.json()["detail"]


def test_escpos_bytes():
    data = printing.render_paper(
        "CUISINE", 7, "terrasse", "Mohamed", None,
        [printing.PrintLine(name="Thé à la menthe", quantity=2,
                            note="Sans sucre", price=12)],
        priced=True)
    assert data.startswith(b"\x1b@")          # ESC @ init
    assert b"\x1dV\x00" in data               # GS V cut
    assert b"\x1bE\x01" in data               # bold on
    assert b"\x1d!\x11" in data               # double size header
    assert "TABLE N° 7".encode("cp1252") in data
    assert "2 x Thé à la menthe".encode("cp1252") in data  # accents cp1252
    assert b"(Sans sucre)" in data
    assert b"TOTAL" in data and b"24.00 DH" in data
