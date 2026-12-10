import importlib.util
import os
import socket
import sqlite3
import threading
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app import backup, printing
from app.db import SessionLocal
from app.models import (
    CafeTable, Destination, Order, OrderItem, OrderStatus, Payment, Waiter,
)


def _wait_for(predicate, timeout=3.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


# --- backup ---------------------------------------------------------------

def _make_db(path: Path):
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE t (v TEXT)")
    conn.execute("INSERT INTO t VALUES ('cafe')")
    conn.commit()
    conn.close()


def test_create_backup_zip_db_and_uploads(tmp_path):
    db_path = tmp_path / "cafe_pos.db"
    _make_db(db_path)
    uploads = tmp_path / "uploads" / "products"
    uploads.mkdir(parents=True)
    (uploads / "espresso.jpg").write_bytes(b"fake-jpeg")
    dest = tmp_path / "backups"

    archive = backup.create_backup(
        db_path=db_path, directory=dest, uploads_dir=tmp_path / "uploads")
    assert archive.parent == dest
    assert archive.name.startswith("cafe-pos-")
    assert archive.suffix == ".zip"
    with zipfile.ZipFile(archive) as zf:
        names = zf.namelist()
        assert "cafe_pos.db" in names
        assert "uploads/products/espresso.jpg" in names
        # The snapshotted DB is a real, readable SQLite database.
        extracted = tmp_path / "restored.db"
        extracted.write_bytes(zf.read("cafe_pos.db"))
    conn = sqlite3.connect(extracted)
    assert conn.execute("SELECT v FROM t").fetchone() == ("cafe",)
    conn.close()


def test_backup_prune_keeps_last_14(tmp_path):
    dest = tmp_path / "backups"
    dest.mkdir()
    for day in range(1, 18):  # 17 archives
        (dest / f"cafe-pos-2026-01-{day:02d}.zip").write_bytes(b"x")
    deleted = backup.prune_backups(dest, keep=14)
    remaining = sorted(p.name for p in dest.glob("*.zip"))
    assert len(remaining) == 14
    assert len(deleted) == 3
    assert remaining[0] == "cafe-pos-2026-01-04.zip"
    assert remaining[-1] == "cafe-pos-2026-01-17.zip"


def test_ensure_daily_backup_once(tmp_path, monkeypatch):
    db_path = tmp_path / "cafe_pos.db"
    _make_db(db_path)
    monkeypatch.setenv("CAFE_BACKUP_DIR", str(tmp_path / "backups"))
    monkeypatch.setattr(backup, "database_path", lambda: db_path)
    monkeypatch.setattr(backup, "UPLOADS_DIR", tmp_path / "uploads")

    first = backup.ensure_daily_backup()
    assert first is not None and first.exists()
    mtime = first.stat().st_mtime_ns
    second = backup.ensure_daily_backup()
    assert second == first
    assert second.stat().st_mtime_ns == mtime  # not recreated same day
    status = backup.backup_status()
    assert status["today_done"] is True
    assert status["count"] == 1
    assert status["last_backup"] == first.name


def test_backup_endpoints_cashier_only(client, cashier_headers):
    assert client.get("/system/backup").status_code == 401
    assert client.post("/system/backup").status_code == 401
    resp = client.post("/system/backup", headers=cashier_headers)
    assert resp.status_code == 200, resp.text
    status = resp.json()
    assert status["today_done"] is True
    assert status["count"] >= 1
    assert status["keep"] == 14
    archive = Path(os.environ["CAFE_BACKUP_DIR"]) / status["last_backup"]
    assert archive.exists()
    got = client.get("/system/backup", headers=cashier_headers).json()
    assert got["last_backup"] == status["last_backup"]


def test_run_py_port_in_use():
    spec = importlib.util.spec_from_file_location(
        "cafe_run", Path(__file__).parent.parent / "run.py")
    run = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(run)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        port = listener.getsockname()[1]
        assert run.port_in_use(port=port) is True
    assert run.port_in_use(port=port) is False


# --- clôture de caisse ------------------------------------------------------

def _insert_paid_order(total, method, discount=0.0, amount=None, change=0.0):
    db = SessionLocal()
    try:
        table = db.query(CafeTable).first()
        waiter = db.query(Waiter).first()
        order = Order(table_id=table.id, waiter_id=waiter.id,
                      status=OrderStatus.paid,
                      paid_at=datetime.now(timezone.utc))
        order.items.append(OrderItem(
            name="Produit clôture", price=total, quantity=1,
            destination=Destination.bar))
        db.add(order)
        db.flush()
        db.add(Payment(order_id=order.id,
                       amount=total - discount if amount is None else amount,
                       discount=discount, change_given=change, method=method))
        db.commit()
        return order.id
    finally:
        db.close()


def _waiter_headers(client, cashier_headers):
    waiter = client.post("/waiters", headers=cashier_headers,
                         json={"name": "Serveur Clôture"}).json()
    resp = client.post("/shifts/start", headers=cashier_headers,
                       json={"waiter_id": waiter["id"], "zone": "salle"})
    assert resp.status_code == 201, resp.text
    token = client.post("/auth/waiter/login", json={
        "waiter_id": waiter["id"], "password": "pw-cloture"}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def test_closure_auth_and_preview_totals(client, cashier_headers):
    assert client.get("/closures/today").status_code == 401
    assert client.post("/closures", json={}).status_code == 401
    waiter = _waiter_headers(client, cashier_headers)
    assert client.get("/closures/today", headers=waiter).status_code == 403
    assert client.post("/closures", headers=waiter,
                       json={"counted_cash": 0}).status_code == 403

    before = client.get("/closures/today", headers=cashier_headers).json()
    # 100 DH cash with 10 DH remise: client hands 110, 20 change back,
    # so espèces encaissées = 90. Plus a 50 DH card sale.
    _insert_paid_order(100, "cash", discount=10, amount=110, change=20)
    _insert_paid_order(50, "card")
    after = client.get("/closures/today", headers=cashier_headers).json()
    assert after["revenue"] == pytest.approx(before["revenue"] + 150)
    assert after["orders_paid"] == before["orders_paid"] + 2
    assert after["cash_total"] == pytest.approx(before["cash_total"] + 90)
    assert after["card_total"] == pytest.approx(before["card_total"] + 50)
    assert after["discounts"] == pytest.approx(before["discounts"] + 10)
    assert after["average_ticket"] == pytest.approx(
        after["revenue"] / after["orders_paid"], abs=0.01)


def test_closure_ecart_double_warn_and_history(client, cashier_headers):
    preview = client.get("/closures/today", headers=cashier_headers).json()
    fond = 200.0
    counted = fond + preview["cash_total"] + 5  # 5 DH too much in drawer
    resp = client.post("/closures", headers=cashier_headers, json={
        "opening_float": fond, "counted_cash": counted,
        "confirm_duplicate": True,
    })
    assert resp.status_code == 201, resp.text
    closure = resp.json()
    assert closure["expected_cash"] == pytest.approx(fond + preview["cash_total"])
    assert closure["difference"] == pytest.approx(5)
    assert closure["revenue"] == pytest.approx(preview["revenue"])
    assert closure["business_date"] == preview["business_date"]

    # Second closure same day without explicit confirmation: refused.
    resp = client.post("/closures", headers=cashier_headers, json={
        "opening_float": fond, "counted_cash": counted,
    })
    assert resp.status_code == 409
    preview2 = client.get("/closures/today", headers=cashier_headers).json()
    assert preview2["already_closed_today"] >= 1
    assert preview2["last_closure_at"]

    # With confirmation it is recorded too.
    resp = client.post("/closures", headers=cashier_headers, json={
        "opening_float": fond,
        "counted_cash": fond + preview2["cash_total"],  # exact: écart 0
        "confirm_duplicate": True,
    })
    assert resp.status_code == 201, resp.text
    assert resp.json()["difference"] == pytest.approx(0)

    history = client.get("/closures", headers=cashier_headers).json()
    assert history[0]["id"] == resp.json()["id"]  # newest first
    assert any(c["id"] == closure["id"] for c in history)


def test_closure_z_prints_on_cashier_printer(
        client, cashier_headers, monkeypatch):
    sent = []
    lock = threading.Lock()

    def fake_send(target, data):
        with lock:
            sent.append((target, data))

    monkeypatch.setattr(printing, "send_raw", fake_send)
    resp = client.put("/printers/settings", headers=cashier_headers, json={
        "auto_print_enabled": True,
        "caisse": {"type": "network", "target": "192.168.1.50", "port": 9100},
        "cuisine": {"type": None, "target": None, "port": 9100},
    })
    assert resp.status_code == 200, resp.text

    preview = client.get("/closures/today", headers=cashier_headers).json()
    resp = client.post("/closures", headers=cashier_headers, json={
        "opening_float": 100,
        "counted_cash": 100 + preview["cash_total"] - 3,  # écart -3
        "confirm_duplicate": True,
    })
    assert resp.status_code == 201, resp.text
    assert _wait_for(lambda: len(sent) == 1), sent
    target, data = sent[0]
    assert target.target == "192.168.1.50"  # cashier printer
    text = data.decode("cp1252", errors="replace")
    assert "CLÔTURE DE CAISSE" in text
    assert "RAPPORT Z" in text
    assert "Espèces attendues" in text
    assert "ÉCART" in text and "-3.00 DH" in text
    assert data.startswith(b"\x1b@")
    assert b"\x1dV\x00" in data  # cut
