import enum
from datetime import date, datetime, timezone

from sqlalchemy import (
    Boolean, Date, DateTime, Enum, Float, ForeignKey, Integer, String, Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Zone(str, enum.Enum):
    salle = "salle"
    terrasse = "terrasse"


class Destination(str, enum.Enum):
    bar = "bar"          # prepared by the barman
    cuisine = "cuisine"  # prepared by the cook
    caisse = "caisse"    # legacy only: migrated to bar at startup, never assigned


class TableStatus(str, enum.Enum):
    free = "free"
    occupied = "occupied"


class OrderStatus(str, enum.Enum):
    open = "open"
    paid = "paid"
    cancelled = "cancelled"


class TicketKind(str, enum.Enum):
    serveur = "serveur"
    bar = "bar"
    cuisine = "cuisine"
    caisse = "caisse"


class TicketStatus(str, enum.Enum):
    pending = "pending"
    preparing = "preparing"
    ready = "ready"
    served = "served"


class Settings(Base):
    __tablename__ = "settings"
    id: Mapped[int] = mapped_column(primary_key=True)
    cafe_name: Mapped[str] = mapped_column(String(120), default="Café")
    cashier_code_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Automatic printer routing (see app/printing.py): the cashier printer
    # gets the bar ticket at order time and the payment receipt on
    # Encaisser; the kitchen printer gets cuisine tickets. type: "windows" (target = printer name) or
    # "network" (target = IP/host, port usually 9100). NULL = not configured.
    auto_print_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    caisse_printer_type: Mapped[str | None] = mapped_column(String(20), nullable=True)
    caisse_printer_target: Mapped[str | None] = mapped_column(String(255), nullable=True)
    caisse_printer_port: Mapped[int] = mapped_column(Integer, default=9100)
    cuisine_printer_type: Mapped[str | None] = mapped_column(String(20), nullable=True)
    cuisine_printer_target: Mapped[str | None] = mapped_column(String(255), nullable=True)
    cuisine_printer_port: Mapped[int] = mapped_column(Integer, default=9100)


class Waiter(Base):
    __tablename__ = "waiters"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    photo_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    pay_day: Mapped[int | None] = mapped_column(Integer, nullable=True)  # day of month
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    password_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    shifts: Mapped[list["Shift"]] = relationship(back_populates="waiter")


class Shift(Base):
    """A waiter's working session; zone is assigned by the cashier at shift start."""
    __tablename__ = "shifts"
    id: Mapped[int] = mapped_column(primary_key=True)
    waiter_id: Mapped[int] = mapped_column(ForeignKey("waiters.id"))
    zone: Mapped[Zone] = mapped_column(Enum(Zone))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    waiter: Mapped[Waiter] = relationship(back_populates="shifts")


class CafeTable(Base):
    __tablename__ = "cafe_tables"
    id: Mapped[int] = mapped_column(primary_key=True)
    number: Mapped[int] = mapped_column(Integer, unique=True)
    zone: Mapped[Zone] = mapped_column(Enum(Zone))
    capacity: Mapped[int] = mapped_column(Integer, default=4)
    status: Mapped[TableStatus] = mapped_column(Enum(TableStatus), default=TableStatus.free)


class MenuItem(Base):
    __tablename__ = "menu_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(160))
    price: Mapped[float] = mapped_column(Float)  # MAD
    destination: Mapped[Destination] = mapped_column(Enum(Destination))
    category: Mapped[str | None] = mapped_column(String(80), nullable=True)
    photo_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class StockItem(Base):
    """Raw materials / consumables only (café, Kleenex, eau 33cl...) - NOT menu items."""
    __tablename__ = "stock_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(160), unique=True)
    unit: Mapped[str] = mapped_column(String(30), default="unité")
    quantity: Mapped[float] = mapped_column(Float, default=0)
    low_threshold: Mapped[float] = mapped_column(Float, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )
    movements: Mapped[list["StockMovement"]] = relationship(back_populates="item")

    @property
    def level(self) -> str:
        return "low" if self.quantity <= self.low_threshold else "ok"


class StockMovement(Base):
    __tablename__ = "stock_movements"
    id: Mapped[int] = mapped_column(primary_key=True)
    stock_item_id: Mapped[int] = mapped_column(ForeignKey("stock_items.id"))
    delta: Mapped[float] = mapped_column(Float)
    reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    item: Mapped[StockItem] = relationship(back_populates="movements")


class Order(Base):
    __tablename__ = "orders"
    id: Mapped[int] = mapped_column(primary_key=True)
    table_id: Mapped[int] = mapped_column(ForeignKey("cafe_tables.id"))
    waiter_id: Mapped[int] = mapped_column(ForeignKey("waiters.id"))
    status: Mapped[OrderStatus] = mapped_column(Enum(OrderStatus), default=OrderStatus.open)
    # "serveur" (waiter app) or "client_qr" (client ordered from the
    # table QR menu). Added to existing DBs by ensure_schema_columns().
    source: Mapped[str] = mapped_column(String(20), default="serveur")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    table: Mapped[CafeTable] = relationship()
    waiter: Mapped[Waiter] = relationship()
    items: Mapped[list["OrderItem"]] = relationship(back_populates="order")
    tickets: Mapped[list["Ticket"]] = relationship(back_populates="order")
    payments: Mapped[list["Payment"]] = relationship(back_populates="order")

    @property
    def total(self) -> float:
        return round(sum(i.price * i.quantity for i in self.items), 2)


class OrderItem(Base):
    __tablename__ = "order_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    menu_item_id: Mapped[int | None] = mapped_column(
        ForeignKey("menu_items.id"), nullable=True
    )
    name: Mapped[str] = mapped_column(String(160))       # snapshot
    price: Mapped[float] = mapped_column(Float)          # snapshot, MAD
    quantity: Mapped[int] = mapped_column(Integer, default=1)
    note: Mapped[str | None] = mapped_column(String(200), nullable=True)
    destination: Mapped[Destination] = mapped_column(Enum(Destination))
    status: Mapped[TicketStatus] = mapped_column(
        Enum(TicketStatus), default=TicketStatus.pending
    )
    order: Mapped[Order] = relationship(back_populates="items")


class Ticket(Base):
    """One printed paper per destination, plus the waiter's copy.

    Snapshots table number / zone / waiter name so the paper always shows
    TABLE N°, emplacement and who served, even if data changes later.
    """
    __tablename__ = "tickets"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    kind: Mapped[TicketKind] = mapped_column(Enum(TicketKind))
    status: Mapped[TicketStatus] = mapped_column(
        Enum(TicketStatus), default=TicketStatus.pending
    )
    table_number: Mapped[int] = mapped_column(Integer)
    zone: Mapped[Zone] = mapped_column(Enum(Zone))
    waiter_name: Mapped[str] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    printed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    ready_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    order: Mapped[Order] = relationship(back_populates="tickets")
    items: Mapped[list["TicketItem"]] = relationship(back_populates="ticket")


class TicketItem(Base):
    __tablename__ = "ticket_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id"))
    order_item_id: Mapped[int] = mapped_column(ForeignKey("order_items.id"))
    name: Mapped[str] = mapped_column(String(160))
    quantity: Mapped[int] = mapped_column(Integer, default=1)
    note: Mapped[str | None] = mapped_column(String(200), nullable=True)
    ticket: Mapped[Ticket] = relationship(back_populates="items")


class Payment(Base):
    __tablename__ = "payments"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    amount: Mapped[float] = mapped_column(Float)
    discount: Mapped[float] = mapped_column(Float, default=0)
    change_given: Mapped[float] = mapped_column(Float, default=0)
    method: Mapped[str] = mapped_column(String(20), default="cash")  # cash | card
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    order: Mapped[Order] = relationship(back_populates="payments")


class CashClosure(Base):
    """Clôture de caisse (rapport Z): end-of-day snapshot, cashier only.

    Totals are frozen at closure time so history stays true even if data
    changes later. expected_cash = opening_float (fond de caisse) +
    cash_total (espèces encaissées); difference (écart) = counted_cash
    (espèces comptées dans le tiroir) - expected_cash. A closure never
    blocks the next day's orders; closing twice the same day is allowed
    only with an explicit confirmation (each closure is recorded).
    New table: create_all() adds it to existing café DBs automatically.
    """
    __tablename__ = "cash_closures"
    id: Mapped[int] = mapped_column(primary_key=True)
    business_date: Mapped[date] = mapped_column(Date)  # local café day
    closed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow)
    revenue: Mapped[float] = mapped_column(Float, default=0)       # CA brut
    orders_paid: Mapped[int] = mapped_column(Integer, default=0)
    cash_total: Mapped[float] = mapped_column(Float, default=0)    # espèces
    card_total: Mapped[float] = mapped_column(Float, default=0)    # carte
    discounts: Mapped[float] = mapped_column(Float, default=0)     # remises
    average_ticket: Mapped[float] = mapped_column(Float, default=0)
    open_orders: Mapped[int] = mapped_column(Integer, default=0)   # non payées
    opening_float: Mapped[float] = mapped_column(Float, default=0)  # fond
    counted_cash: Mapped[float] = mapped_column(Float, default=0)   # comptées
    expected_cash: Mapped[float] = mapped_column(Float, default=0)  # attendues
    difference: Mapped[float] = mapped_column(Float, default=0)     # écart
