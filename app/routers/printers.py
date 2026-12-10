from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from .. import printing
from ..db import get_db
from ..deps import require_cashier
from ..schemas import PrinterConfig, PrinterSettings

router = APIRouter(prefix="/printers", tags=["printers"])


def _out(settings) -> PrinterSettings:
    targets = printing.printer_targets(settings)
    return PrinterSettings(
        auto_print_enabled=bool(settings.auto_print_enabled),
        caisse=PrinterConfig(type=targets["caisse"].type,
                             target=targets["caisse"].target,
                             port=targets["caisse"].port),
        cuisine=PrinterConfig(type=targets["cuisine"].type,
                              target=targets["cuisine"].target,
                              port=targets["cuisine"].port),
    )


@router.get("/settings", response_model=PrinterSettings)
def get_printer_settings(
    db: Session = Depends(get_db), _: dict = Depends(require_cashier)
):
    return _out(printing.settings_row(db))


@router.put("/settings", response_model=PrinterSettings)
def put_printer_settings(
    body: PrinterSettings,
    db: Session = Depends(get_db), _: dict = Depends(require_cashier),
):
    settings = printing.settings_row(db)
    settings.auto_print_enabled = body.auto_print_enabled
    settings.caisse_printer_type = body.caisse.type
    settings.caisse_printer_target = body.caisse.target
    settings.caisse_printer_port = body.caisse.port
    settings.cuisine_printer_type = body.cuisine.type
    settings.cuisine_printer_target = body.cuisine.target
    settings.cuisine_printer_port = body.cuisine.port
    db.commit()
    db.refresh(settings)
    return _out(settings)


@router.post("/{which}/test")
def test_printer(
    which: str,
    db: Session = Depends(get_db), _: dict = Depends(require_cashier),
):
    """Print a test page on the saved caisse/cuisine printer (synchronous,
    so the cashier sees success/failure right away). Works even when
    auto-print is disabled."""
    if which not in ("caisse", "cuisine"):
        raise HTTPException(404, "Imprimante inconnue (caisse ou cuisine)")
    target = printing.printer_targets(printing.settings_row(db))[which]
    if not target.configured:
        raise HTTPException(
            400, f"Imprimante {which} non configurée : choisissez un type "
                 "et un nom/adresse, puis Enregistrer")
    try:
        printing.send_raw(target, printing.render_test(which))
    except printing.PrinterError as exc:
        raise HTTPException(502, str(exc)) from exc
    return {"ok": True, "printer": which}
