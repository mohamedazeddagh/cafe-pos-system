from .config import DATABASE_URL

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import declarative_base, sessionmaker

connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=connect_args)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
Base = declarative_base()


def ensure_schema_columns() -> None:
    """Tiny additive migration for existing café DBs (no Alembic yet).

    create_all() never adds columns to an existing table, so add
    tickets.printed_at / ready_at here if an older database is missing
    them, and migrate legacy menu destination "caisse" to "bar".
    """
    inspector = inspect(engine)
    tables = inspector.get_table_names()
    if "tickets" in tables:
        columns = {c["name"] for c in inspector.get_columns("tickets")}
        for column in ("printed_at", "ready_at"):
            if column not in columns:
                with engine.begin() as conn:
                    conn.execute(text(
                        f"ALTER TABLE tickets ADD COLUMN {column} DATETIME"
                    ))
    # Menu has only Barman / Cuisinier now: former "caisse" (direct)
    # products (waters/drinks) move to the barman so they don't vanish.
    # Idempotent; historical order_items/tickets are left untouched.
    # Printer routing settings on the single settings row.
    if "settings" in tables:
        columns = {c["name"] for c in inspector.get_columns("settings")}
        additions = {
            "auto_print_enabled": "BOOLEAN DEFAULT 1",
            "caisse_printer_type": "VARCHAR(20)",
            "caisse_printer_target": "VARCHAR(255)",
            "caisse_printer_port": "INTEGER DEFAULT 9100",
            "cuisine_printer_type": "VARCHAR(20)",
            "cuisine_printer_target": "VARCHAR(255)",
            "cuisine_printer_port": "INTEGER DEFAULT 9100",
        }
        for column, ddl in additions.items():
            if column not in columns:
                with engine.begin() as conn:
                    conn.execute(text(
                        f"ALTER TABLE settings ADD COLUMN {column} {ddl}"
                    ))
    # Client QR menu: orders.source distinguishes waiter orders from
    # client_qr orders in the caisse.
    if "orders" in tables:
        columns = {c["name"] for c in inspector.get_columns("orders")}
        if "source" not in columns:
            with engine.begin() as conn:
                conn.execute(text(
                    "ALTER TABLE orders ADD COLUMN source "
                    "VARCHAR(20) DEFAULT 'serveur'"
                ))
    if "menu_items" in tables:
        with engine.begin() as conn:
            conn.execute(text(
                "UPDATE menu_items SET destination = 'bar' "
                "WHERE destination = 'caisse'"
            ))


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
