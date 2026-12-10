from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from .models import Destination, TicketKind, TicketStatus, Zone


# --- auth ---
class WaiterLoginIn(BaseModel):
    waiter_id: int
    password: str


class CashierLoginIn(BaseModel):
    code: str


class TokenOut(BaseModel):
    token: str
    role: str
    waiter_id: int | None = None
    waiter_name: str | None = None


# --- waiters / shifts ---
class WaiterIn(BaseModel):
    name: str
    photo_url: str | None = None
    pay_day: int | None = Field(default=None, ge=1, le=31)
    password: str | None = None


class WaiterPatch(BaseModel):
    name: str | None = None
    photo_url: str | None = None
    pay_day: int | None = Field(default=None, ge=1, le=31)
    active: bool | None = None


class WaiterOut(BaseModel):
    id: int
    name: str
    photo_url: str | None
    pay_day: int | None
    active: bool
    has_password: bool
    on_shift: bool = False
    shift_zone: Zone | None = None


class PasswordIn(BaseModel):
    password: str


class WaiterProfileOut(BaseModel):
    waiter_id: int
    name: str
    zone: Zone | None = None
    shift_started_at: datetime | None = None
    orders_taken: int = 0


class ShiftStartIn(BaseModel):
    waiter_id: int
    zone: Zone


class ShiftOut(BaseModel):
    id: int
    waiter_id: int
    waiter_name: str
    zone: Zone
    started_at: datetime
    ended_at: datetime | None


# --- tables ---
class TableIn(BaseModel):
    number: int
    zone: Zone
    capacity: int = 4


class TablePatch(BaseModel):
    number: int | None = None
    zone: Zone | None = None
    capacity: int | None = None


class TableOut(BaseModel):
    id: int
    number: int
    zone: Zone
    capacity: int
    status: str
    open_order_id: int | None = None
    # Real open-order data for occupied table cards (None/0 when free).
    open_order_total: float | None = None
    open_order_created_at: datetime | None = None
    ready_tickets: int = 0


# --- menu ---
class MenuItemIn(BaseModel):
    name: str
    price: float = Field(ge=0)
    destination: Destination
    category: str | None = None
    photo_url: str | None = None

    @field_validator("destination", mode="before")
    @classmethod
    def _no_caisse_destination(cls, value):
        # Menu stations are Barman / Cuisinier only; legacy "caisse"
        # (direct) products are normalized to the barman.
        return "bar" if value == Destination.caisse or value == "caisse" else value


class MenuItemPatch(BaseModel):
    name: str | None = None
    price: float | None = Field(default=None, ge=0)
    destination: Destination | None = None
    category: str | None = None
    photo_url: str | None = None
    active: bool | None = None

    @field_validator("destination", mode="before")
    @classmethod
    def _no_caisse_destination(cls, value):
        # Menu stations are Barman / Cuisinier only; legacy "caisse"
        # (direct) products are normalized to the barman.
        return "bar" if value == Destination.caisse or value == "caisse" else value


class MenuItemOut(BaseModel):
    id: int
    name: str
    price: float
    destination: Destination
    category: str | None
    photo_url: str | None
    active: bool


# --- stock ---
class StockItemIn(BaseModel):
    name: str
    unit: str = "unité"
    quantity: float = 0
    low_threshold: float = 0


class StockItemPatch(BaseModel):
    name: str | None = None
    unit: str | None = None
    quantity: float | None = None
    low_threshold: float | None = None


class StockAdjustIn(BaseModel):
    delta: float
    reason: str | None = None


class StockItemOut(BaseModel):
    id: int
    name: str
    unit: str
    quantity: float
    low_threshold: float
    level: str  # "ok" (green) | "low" (red)
    level_ratio: float  # quantity / low_threshold, for the level bar (capped in UI)


class StockMovementOut(BaseModel):
    id: int
    stock_item_id: int
    delta: float
    reason: str | None
    created_at: datetime


# --- orders / tickets / payments ---
class OrderItemIn(BaseModel):
    menu_item_id: int
    quantity: int = Field(default=1, ge=1, le=20)
    note: str | None = Field(default=None, max_length=200)


class OrderIn(BaseModel):
    table_id: int
    items: list[OrderItemIn] = Field(min_length=1)


class OrderItemOut(BaseModel):
    id: int
    menu_item_id: int | None
    name: str
    price: float
    quantity: int
    note: str | None
    destination: Destination
    status: TicketStatus


class TicketItemOut(BaseModel):
    id: int
    order_item_id: int
    name: str
    quantity: int
    note: str | None


class TicketOut(BaseModel):
    id: int
    order_id: int
    order_status: str  # open / paid / cancelled — caisse list routing
    kind: TicketKind
    status: TicketStatus
    table_number: int
    zone: Zone
    waiter_name: str
    created_at: datetime
    printed_at: datetime | None = None
    ready_at: datetime | None = None
    items: list[TicketItemOut]


class TicketPrintedIn(BaseModel):
    ticket_ids: list[int] = Field(min_length=1)


class TicketStatusIn(BaseModel):
    status: TicketStatus


class PaymentIn(BaseModel):
    order_id: int
    amount: float = Field(ge=0)
    discount: float = Field(default=0, ge=0)
    method: str = "cash"


class PaymentOut(BaseModel):
    id: int
    order_id: int
    amount: float
    discount: float
    change_given: float
    method: str
    created_at: datetime


class OrderOut(BaseModel):
    id: int
    table_id: int
    table_number: int
    zone: Zone
    waiter_id: int
    waiter_name: str
    status: str
    source: str = "serveur"  # serveur | client_qr
    total: float
    created_at: datetime
    paid_at: datetime | None = None
    # Latest payment, so the caisse can reprint/download the receipt
    # from Derniers tickets with remise / moyen / monnaie intact.
    payment: PaymentOut | None = None
    items: list[OrderItemOut]
    tickets: list[TicketOut]


# --- client QR menu (public, table QR code, no login) ---
class ClientOrderIn(BaseModel):
    table: int  # table NUMBER printed on the QR card
    items: list[OrderItemIn] = Field(min_length=1, max_length=30)
    note: str | None = Field(default=None, max_length=200)

    @field_validator("note", mode="before")
    @classmethod
    def _trim_note(cls, value):
        if isinstance(value, str):
            return value.strip() or None
        return value


class ClientAdditionOut(BaseModel):
    order_id: int
    status: str  # open | paid | cancelled
    source: str
    total: float
    items: list[OrderItemOut]
    # Preparation state of the latest round, for the confirmation screen:
    # en_preparation | pret | servi | payee
    preparation: str


class ClientMenuOut(BaseModel):
    cafe_name: str
    table_id: int
    table_number: int
    zone: Zone
    table_status: str
    menu: list[MenuItemOut]
    addition: ClientAdditionOut | None = None


# --- printers (automatic routing: caisse vs cuisine) ---
class PrinterConfig(BaseModel):
    """One physical printer: Windows printer name, or network IP/host:port.
    type=None means not configured (auto-print skips it silently)."""
    type: Literal["windows", "network"] | None = None
    target: str | None = None  # printer name (windows) or IP/host (network)
    port: int = Field(default=9100, ge=1, le=65535)

    @field_validator("target", mode="before")
    @classmethod
    def _trim_target(cls, value):
        if isinstance(value, str):
            return value.strip() or None
        return value

    @model_validator(mode="after")
    def _target_required(self):
        if self.type and not self.target:
            raise ValueError(
                "Nom d'imprimante ou adresse IP requis pour ce type d'imprimante")
        if not self.type:
            self.target = None
        return self


class PrinterSettings(BaseModel):
    auto_print_enabled: bool = True
    caisse: PrinterConfig = PrinterConfig()
    cuisine: PrinterConfig = PrinterConfig()


# --- clôture de caisse (rapport Z, fin de journée) ---
class ClosureTotals(BaseModel):
    business_date: date
    revenue: float          # chiffre d'affaires brut du jour
    orders_paid: int
    cash_total: float       # espèces encaissées (net de monnaie rendue)
    card_total: float       # carte
    discounts: float        # remises
    average_ticket: float   # ticket moyen
    open_orders: int        # commandes non payées (avertissement)
    open_orders_total: float = 0


class ClosurePreviewOut(ClosureTotals):
    already_closed_today: int = 0        # clôtures déjà faites aujourd'hui
    last_closure_at: datetime | None = None


class ClosureIn(BaseModel):
    opening_float: float = Field(default=0, ge=0)   # fond de caisse
    counted_cash: float = Field(default=0, ge=0)    # espèces comptées
    # Required to close a second time the same day (anti double-clic).
    confirm_duplicate: bool = False


class ClosureOut(ClosureTotals):
    id: int
    closed_at: datetime
    opening_float: float
    counted_cash: float
    expected_cash: float    # fond + espèces
    difference: float       # écart = comptées - attendues


# --- sauvegarde automatique ---
class BackupStatusOut(BaseModel):
    backup_dir: str
    keep: int
    count: int
    last_backup: str | None = None
    last_backup_at: str | None = None
    last_backup_size: int | None = None
    today_done: bool = False
