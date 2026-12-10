import os
import tempfile

# Must be set before importing the app.
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(
    tempfile.mkdtemp(prefix="cafe-pos-test-"), "test.db"
)
os.environ["CAFE_UPLOADS_DIR"] = tempfile.mkdtemp(prefix="cafe-pos-uploads-")
os.environ["CAFE_BACKUP_DIR"] = tempfile.mkdtemp(prefix="cafe-pos-backups-")
os.environ["CAFE_BACKUP_SCHEDULER"] = "0"  # tests trigger backups explicitly
os.environ["CAFE_SECRET_KEY"] = "test-secret"
os.environ["CAFE_CASHIER_CODE"] = "test-cashier-code"

import pytest
from fastapi.testclient import TestClient

from app.db import Base, SessionLocal, engine
from app.main import app
from app.models import (
    CafeTable, Destination, MenuItem, Settings, StockItem, Waiter, Zone,
)
from app.security import hash_password

CASHIER_CODE = "test-cashier-code"


@pytest.fixture(scope="session")
def client():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    db.add(Settings(id=1, cafe_name="Café Test",
                    cashier_code_hash=hash_password(CASHIER_CODE)))
    db.add_all([Waiter(name=f"Serveur {i}") for i in range(1, 5)])
    db.add(CafeTable(number=1, zone=Zone.salle))
    db.add(CafeTable(number=7, zone=Zone.terrasse))
    db.add_all([
        MenuItem(name="Espresso", price=12, destination=Destination.bar),
        MenuItem(name="Panini poulet", price=28, destination=Destination.cuisine),
        MenuItem(name="Eau 33cl", price=5, destination=Destination.bar),
    ])
    db.add(StockItem(name="Café", unit="kg", quantity=5, low_threshold=1))
    db.commit()
    db.close()
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(scope="session")
def cashier_headers(client):
    resp = client.post("/auth/cashier/login", json={"code": CASHIER_CODE})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['token']}"}
