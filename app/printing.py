"""Automatic ESC/POS printer routing (no extra dependencies).

Mohamed's logic: the waiter sends the order from his phone and the paper
comes out by itself, no button click:
  * cuisine ticket  -> KITCHEN printer
  * bar ticket      -> CASHIER printer (the barman is next to the cashier)
  * payment receipt -> CASHIER printer, ONLY on Encaisser when the clients
                       finish and come to pay (all items + total + payment
                       details). No client/serveur bill at order time.
Only tickets with items print. If auto-print is disabled or a printer is
not configured, that ticket is skipped silently (manual print buttons in
the caisse app remain as fallback).

Transports: network printer (IP/host:9100, raw socket) or Windows printer
by name (ctypes winspool, RAW datatype). Printing runs in a background
thread after the order/payment commit: it never blocks or fails the API.
tickets.printed_at is stamped only on success; failures broadcast a
print_failed WebSocket event so the caisse shows a toast.
"""
import socket
import sys
import threading
import textwrap
from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from .db import SessionLocal
from .events import hub
from .models import (
    CashClosure, Order, OrderItem, Payment, Settings, Ticket, TicketKind,
    utcnow,
)

WIDTH = 42  # characters per line on 80mm paper (Font A)


class PrinterError(Exception):
    """A printer could not be reached / refused the job (French message)."""


@dataclass
class PrinterTarget:
    type: str | None = None      # "windows" | "network" | None
    target: str | None = None    # printer name or IP/host
    port: int = 9100

    @property
    def configured(self) -> bool:
        return bool(self.type and self.target)


def settings_row(db: Session) -> Settings:
    row = db.get(Settings, 1)
    if row is None:
        row = Settings(id=1)
        db.add(row)
        db.commit()
        db.refresh(row)
    return row


def printer_targets(settings: Settings) -> dict[str, PrinterTarget]:
    return {
        "caisse": PrinterTarget(settings.caisse_printer_type,
                                settings.caisse_printer_target,
                                settings.caisse_printer_port or 9100),
        "cuisine": PrinterTarget(settings.cuisine_printer_type,
                                 settings.cuisine_printer_target,
                                 settings.cuisine_printer_port or 9100),
    }


# --- ESC/POS rendering -------------------------------------------------------
_ESC = b"\x1b"
_GS = b"\x1d"
_INIT = _ESC + b"@"                 # initialize
_CODEPAGE = _ESC + b"t\x10"         # WPC1252 (accents: é è ° ...)
_ALIGN_LEFT = _ESC + b"a\x00"
_ALIGN_CENTER = _ESC + b"a\x01"
_BOLD_ON = _ESC + b"E\x01"
_BOLD_OFF = _ESC + b"E\x00"
_DOUBLE = _GS + b"!\x11"            # double width + height
_NORMAL = _GS + b"!\x00"
_FEED = _ESC + b"d\x03"
_CUT = _GS + b"V\x00"               # full cut


def _enc(text: str) -> bytes:
    return text.encode("cp1252", errors="replace")


def _line(text: str = "") -> bytes:
    return _enc(text) + b"\n"


def _rule() -> bytes:
    return _line("-" * WIDTH)


def _money(amount: float) -> str:
    return f"{amount:.2f} DH"


def _priced_line(left: str, amount: float) -> bytes:
    right = _money(amount)
    if len(left) + 1 + len(right) > WIDTH:
        left = left[:WIDTH - len(right) - 1]
    return _line(left + right.rjust(WIDTH - len(left)))


def _local_when(dt: datetime | None) -> str:
    if dt is None:
        dt = utcnow()
    if dt.tzinfo is None:  # SQLite stores naive UTC
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone().strftime("%d/%m/%Y %H:%M")


@dataclass
class PrintLine:
    name: str
    quantity: int
    note: str | None = None
    price: float | None = None  # unit price; set only on priced papers


@dataclass
class PrintJob:
    printer: str                # "caisse" | "cuisine"
    target: PrinterTarget
    data: bytes
    ticket_id: int | None = None
    kind: str = ""              # ticket kind / "receipt" / "test"
    payment_id: int | None = None
    label: str = ""             # for the failure toast


def render_paper(title: str, table_number: int, zone: str, waiter_name: str,
                 when: datetime | None, lines: list[PrintLine],
                 priced: bool, footer: list[str] | None = None,
                 totals: list[tuple[str, float]] | None = None) -> bytes:
    """One 80mm ESC/POS paper: header, TABLE N°, items, totals, cut."""
    out = [_INIT, _CODEPAGE, _ALIGN_CENTER, _BOLD_ON, _line(f"*** {title} ***"),
           _DOUBLE, _line(f"TABLE N° {table_number}"), _NORMAL, _BOLD_OFF,
           _line(zone.capitalize()),
           _line(f"Serveur : {waiter_name}"),
           _line(_local_when(when)),
           _ALIGN_LEFT, _rule()]
    total = 0.0
    for item in lines:
        left = f"{item.quantity} x {item.name}"
        if priced and item.price is not None:
            amount = item.price * item.quantity
            total += amount
            out.append(_priced_line(left, amount))
        else:
            for chunk in textwrap.wrap(left, WIDTH) or [left]:
                out.append(_line(chunk))
        if item.note:
            for chunk in textwrap.wrap(f"   ({item.note})", WIDTH):
                out.append(_line(chunk))
    out.append(_rule())
    if totals is None and priced:
        totals = [("TOTAL", round(total, 2))]
    for label, amount in totals or []:
        out += [_BOLD_ON, _priced_line(label, amount), _BOLD_OFF]
    for text in footer or []:
        out += [_ALIGN_CENTER, _line(text), _ALIGN_LEFT]
    out += [_FEED, _CUT]
    return b"".join(out)


_KIND_TITLE = {
    TicketKind.cuisine: "CUISINE",
    TicketKind.bar: "BAR",
    TicketKind.serveur: "CLIENT",
    TicketKind.caisse: "CAISSE",
}
# Which physical printer each ticket kind goes to at order time.
# serveur/caisse kinds are absent on purpose: no client bill is printed
# when the order is sent; the only client paper is the payment receipt
# printed on Encaisser.
_KIND_PRINTER = {
    TicketKind.cuisine: "cuisine",
    TicketKind.bar: "caisse",      # barman is next to the cashier
}


def render_ticket(ticket: Ticket, prices: dict[int, float]) -> bytes:
    priced = ticket.kind in (TicketKind.serveur, TicketKind.caisse)
    lines = [
        PrintLine(name=i.name, quantity=i.quantity, note=i.note,
                  price=prices.get(i.order_item_id) if priced else None)
        for i in ticket.items
    ]
    return render_paper(
        _KIND_TITLE[ticket.kind], ticket.table_number, ticket.zone.value,
        ticket.waiter_name, ticket.created_at, lines, priced,
        footer=[f"Commande #{ticket.order_id} - Billet #{ticket.id}"])


def render_receipt(order: Order, payment: Payment) -> bytes:
    lines = [PrintLine(name=i.name, quantity=i.quantity, note=i.note,
                       price=i.price) for i in order.items]
    subtotal = order.total
    total_paid = round(subtotal - payment.discount, 2)
    totals = [("Sous-total", subtotal)]
    if payment.discount:
        totals.append(("Remise", -payment.discount))
    totals.append(("TOTAL PAYÉ", total_paid))
    footer = [f"Paiement : {'Carte' if payment.method == 'card' else 'Espèces'}"]
    if payment.method == "cash":
        footer.append(f"Montant reçu : {_money(payment.amount)}")
        footer.append(f"Monnaie rendue : {_money(payment.change_given)}")
    footer += [f"Commande #{order.id}", "Merci de votre visite !"]
    return render_paper(
        "Ticket de caisse", order.table.number, order.table.zone.value,
        order.waiter.name, payment.created_at, lines, priced=True,
        totals=totals, footer=footer)


def render_closure(closure: CashClosure) -> bytes:
    """Rapport Z paper: the day's totals + cash count check (écart)."""
    day = closure.business_date.strftime("%d/%m/%Y")
    out = [_INIT, _CODEPAGE, _ALIGN_CENTER, _BOLD_ON,
           _line("*** CLÔTURE DE CAISSE ***"),
           _DOUBLE, _line("RAPPORT Z"), _NORMAL, _BOLD_OFF,
           _line(f"Journée du {day}"),
           _line(f"Clôturée le {_local_when(closure.closed_at)}"),
           _ALIGN_LEFT, _rule()]
    rows = [
        ("Chiffre d'affaires", closure.revenue),
        ("Espèces", closure.cash_total),
        ("Carte", closure.card_total),
        ("Remises", -closure.discounts),
        ("Ticket moyen", closure.average_ticket),
    ]
    for label, amount in rows:
        out.append(_priced_line(label, amount))
    out.append(_line(f"Commandes payées : {closure.orders_paid}"))
    if closure.open_orders:
        out.append(_line(
            f"Commandes non payées : {closure.open_orders}"))
    out.append(_rule())
    out.append(_priced_line("Fond de caisse", closure.opening_float))
    out.append(_priced_line("Espèces attendues", closure.expected_cash))
    out.append(_priced_line("Espèces comptées", closure.counted_cash))
    out += [_BOLD_ON, _priced_line("ÉCART", closure.difference), _BOLD_OFF,
            _rule(), _ALIGN_CENTER,
            _line(f"Clôture #{closure.id} - Café POS"), _FEED, _CUT]
    return b"".join(out)


def render_test(printer: str) -> bytes:
    label = "CAISSE" if printer == "caisse" else "CUISINE"
    return render_paper(
        f"TEST {label}", 0, "Test", "Café POS", utcnow(),
        [PrintLine(name="Impression de test réussie", quantity=1)],
        priced=False, footer=["Café POS - imprimante OK"])


# --- transports --------------------------------------------------------------
def send_raw(target: PrinterTarget, data: bytes) -> None:
    """Send raw ESC/POS bytes. Raises PrinterError on any failure.
    (Module-level on purpose: tests monkeypatch this.)"""
    if target.type == "network":
        _send_network(target, data)
    elif target.type == "windows":
        _send_windows(target, data)
    else:
        raise PrinterError("Imprimante non configurée")


def _send_network(target: PrinterTarget, data: bytes) -> None:
    try:
        with socket.create_connection((target.target, target.port),
                                      timeout=5) as sock:
            sock.sendall(data)
    except OSError as exc:
        raise PrinterError(
            f"Imprimante réseau injoignable ({target.target}:{target.port}) : {exc}"
        ) from exc


def _send_windows(target: PrinterTarget, data: bytes) -> None:
    if sys.platform != "win32":
        raise PrinterError(
            "Imprimante Windows : le serveur doit tourner sur le PC Windows")
    import ctypes
    from ctypes import wintypes

    class DOC_INFO_1W(ctypes.Structure):
        _fields_ = [("pDocName", wintypes.LPWSTR),
                    ("pOutputFile", wintypes.LPWSTR),
                    ("pDatatype", wintypes.LPWSTR)]

    winspool = ctypes.WinDLL("winspool.drv", use_last_error=True)
    handle = wintypes.HANDLE()
    if not winspool.OpenPrinterW(target.target, ctypes.byref(handle), None):
        raise PrinterError(
            f"Imprimante Windows introuvable : {target.target} "
            f"(erreur {ctypes.get_last_error()})")
    try:
        doc = DOC_INFO_1W("Café POS", None, "RAW")
        if not winspool.StartDocPrinterW(handle, 1, ctypes.byref(doc)):
            raise PrinterError(
                f"Impression refusée par {target.target} "
                f"(erreur {ctypes.get_last_error()})")
        try:
            if not winspool.StartPagePrinter(handle):
                raise PrinterError(
                    f"Impression refusée par {target.target} "
                    f"(erreur {ctypes.get_last_error()})")
            try:
                written = wintypes.DWORD(0)
                buffer = ctypes.create_string_buffer(data, len(data))
                if not winspool.WritePrinter(
                        handle, buffer, len(data), ctypes.byref(written)):
                    raise PrinterError(
                        f"Écriture vers {target.target} échouée "
                        f"(erreur {ctypes.get_last_error()})")
            finally:
                winspool.EndPagePrinter(handle)
        finally:
            winspool.EndDocPrinter(handle)
    finally:
        winspool.ClosePrinter(handle)


# --- background dispatch -----------------------------------------------------
_claimed_tickets: set[int] = set()
_claimed_payments: set[int] = set()
_claimed_closures: set[int] = set()
_claim_lock = threading.Lock()


def _claim(registry: set[int], key: int) -> bool:
    """Print once per ticket/payment creation, even if triggered twice."""
    with _claim_lock:
        if key in registry:
            return False
        registry.add(key)
        return True


def _run_jobs(jobs: list[PrintJob]) -> None:
    for job in jobs:
        try:
            send_raw(job.target, job.data)
        except Exception as exc:  # never break order/payment
            message = f"Échec impression {job.label} : {exc}"
            hub.publish("print_failed", {
                "printer": job.printer, "kind": job.kind,
                "ticket_id": job.ticket_id, "payment_id": job.payment_id,
                "error": str(exc), "message": message,
            })
            continue
        if job.ticket_id is not None:
            db = SessionLocal()
            try:
                ticket = db.get(Ticket, job.ticket_id)
                if ticket is not None and ticket.printed_at is None:
                    ticket.printed_at = utcnow()
                    db.commit()
            finally:
                db.close()
            hub.publish("tickets_printed", {"ticket_ids": [job.ticket_id]})
        hub.publish("print_done", {
            "printer": job.printer, "kind": job.kind,
            "ticket_id": job.ticket_id, "payment_id": job.payment_id,
        })


def _dispatch(jobs: list[PrintJob]) -> threading.Thread | None:
    if not jobs:
        return None
    thread = threading.Thread(target=_run_jobs, args=(jobs,), daemon=True,
                              name="cafe-pos-print")
    thread.start()
    return thread


def queue_order_tickets(db: Session, ticket_ids: list[int]) -> threading.Thread | None:
    """Auto-print a fresh round of tickets (called after order commit)."""
    settings = settings_row(db)
    if not settings.auto_print_enabled:
        return None
    targets = printer_targets(settings)
    tickets = [db.get(Ticket, tid) for tid in ticket_ids]
    order_ids = {t.order_id for t in tickets if t is not None}
    prices = {
        item.id: item.price
        for item in db.query(OrderItem).filter(OrderItem.order_id.in_(order_ids))
    } if order_ids else {}
    jobs: list[PrintJob] = []
    # Cuisine ticket to the kitchen, bar ticket to the cashier. Nothing else.
    order = {TicketKind.cuisine: 0, TicketKind.bar: 1,
             TicketKind.caisse: 2, TicketKind.serveur: 3}
    for ticket in sorted((t for t in tickets if t is not None),
                         key=lambda t: order[t.kind]):
        if not ticket.items:
            continue
        printer = _KIND_PRINTER.get(ticket.kind)
        if printer is None:
            continue  # serveur/client bill: never printed at order time
        target = targets[printer]
        if not target.configured:
            continue  # skip silently, manual button remains
        if not _claim(_claimed_tickets, ticket.id):
            continue
        jobs.append(PrintJob(
            printer=printer, target=target,
            data=render_ticket(ticket, prices),
            ticket_id=ticket.id, kind=ticket.kind.value,
            label=printer))
    return _dispatch(jobs)


def queue_payment_receipt(db: Session, payment_id: int) -> threading.Thread | None:
    """Auto-print the payment receipt on the cashier printer (after commit)."""
    settings = settings_row(db)
    if not settings.auto_print_enabled:
        return None
    target = printer_targets(settings)["caisse"]
    if not target.configured:
        return None
    payment = db.get(Payment, payment_id)
    if payment is None or not _claim(_claimed_payments, payment.id):
        return None
    job = PrintJob(
        printer="caisse", target=target,
        data=render_receipt(payment.order, payment),
        kind="receipt", payment_id=payment.id, label="caisse")
    return _dispatch([job])


def queue_closure_z(db: Session, closure_id: int) -> threading.Thread | None:
    """Print the rapport Z on the cashier printer (after closure commit).

    Same rules as the receipt: auto-print toggle + configured caisse
    printer, background thread, failure only toasts in the caisse app.
    """
    settings = settings_row(db)
    if not settings.auto_print_enabled:
        return None
    target = printer_targets(settings)["caisse"]
    if not target.configured:
        return None
    closure = db.get(CashClosure, closure_id)
    if closure is None or not _claim(_claimed_closures, closure.id):
        return None
    job = PrintJob(
        printer="caisse", target=target,
        data=render_closure(closure),
        kind="closure_z", label="caisse")
    return _dispatch([job])
