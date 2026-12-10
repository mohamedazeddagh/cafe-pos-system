"""Seed starter data. Idempotent: safe to run again.

The cashier code comes from the CAFE_CASHIER_CODE environment variable
(see .env.example for the placeholder). It is stored hashed, never in code.
"""
import os
import sys

from app.db import Base, SessionLocal, engine
from app.models import (
    CafeTable, Destination, MenuItem, Settings, StockItem, StockMovement,
    Waiter, Zone,
)
from app.security import hash_password

MENU = [
    # name, price MAD, destination, category
    ("Espresso", 12, Destination.bar, "Cafés"),
    ("Café crème", 15, Destination.bar, "Cafés"),
    ("Cappuccino", 18, Destination.bar, "Cafés"),
    ("Thé à la menthe", 12, Destination.bar, "Thés"),
    ("Jus d'orange", 20, Destination.bar, "Jus"),
    ("Croissant", 10, Destination.cuisine, "Viennoiserie"),
    ("Msemen", 8, Destination.cuisine, "Viennoiserie"),
    ("Panini poulet", 28, Destination.cuisine, "Snacks"),
    ("Pizza margherita", 45, Destination.cuisine, "Plats"),
    ("Salade niçoise", 35, Destination.cuisine, "Plats"),
    ("Tiramisu", 25, Destination.cuisine, "Desserts"),
    ("Eau 33cl", 5, Destination.bar, "Boissons"),
    ("Eau 1L", 8, Destination.bar, "Boissons"),
]

STOCK = [
    # name, unit, quantity, low_threshold
    ("Café", "kg", 5, 1),
    ("Lait", "L", 12, 3),
    ("Sucre", "kg", 4, 1),
    ("Kleenex", "boîte", 20, 5),
    ("Papier hygiénique", "rouleau", 24, 6),
    ("Eau 33cl", "bouteille", 48, 12),
    ("Eau 1L", "bouteille", 24, 6),
]


def main() -> int:
    code = os.getenv("CAFE_CASHIER_CODE")
    if not code or code == "CHANGE_ME_CASHIER_CODE":
        print("Set CAFE_CASHIER_CODE in the environment first "
              "(see .env.example), then re-run seed.py.")
        return 1
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        settings = db.get(Settings, 1)
        if settings is None:
            settings = Settings(id=1, cafe_name="Café")
            db.add(settings)
        settings.cashier_code_hash = hash_password(code)

        for i in range(1, 5):  # 4 waiters, no password yet (set at first login)
            name = f"Serveur {i}"
            if not db.query(Waiter).filter(Waiter.name == name).first():
                db.add(Waiter(name=name))

        for number in range(1, 13):
            if not db.query(CafeTable).filter(CafeTable.number == number).first():
                db.add(CafeTable(
                    number=number,
                    zone=Zone.salle if number <= 6 else Zone.terrasse,
                ))

        for name, price, destination, category in MENU:
            if not db.query(MenuItem).filter(MenuItem.name == name).first():
                db.add(MenuItem(name=name, price=price,
                                destination=destination, category=category))

        for name, unit, quantity, threshold in STOCK:
            if not db.query(StockItem).filter(StockItem.name == name).first():
                item = StockItem(name=name, unit=unit, quantity=quantity,
                                 low_threshold=threshold)
                db.add(item)
                db.flush()
                db.add(StockMovement(stock_item_id=item.id, delta=quantity,
                                     reason="Stock initial"))
        db.commit()
        print("Seed OK: 4 serveurs, 12 tables (6 salle / 6 terrasse), "
              f"{len(MENU)} produits menu, {len(STOCK)} articles stock.")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
