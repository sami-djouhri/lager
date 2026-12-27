"""Bon bucht ein (seit 2026-12-25). Regeln in `app/services/bon.py`; hier wird nur geformt."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import begin_immediate, get_db
from app.domain import DomainError
from app.events import INVENTORY_RESTOCKED, emit
from app.models import BonKuerzel
from app.schemas import BonIn, BonOut
from app.services.bon import BonService

router = APIRouter(prefix="/api/bon", tags=["bon"])


@router.post("/pruefen", response_model=BonOut)
def bon_pruefen(body: BonIn, db: Session = Depends(get_db)):
    """Zeigt, was der Bon buchen wuerde: Ware, Nebenzeilen, offene Kuerzel. Schreibt nichts."""
    return BonService(db).pruefen(body)


@router.post("/buchen", response_model=BonOut)
def bon_buchen(body: BonIn, db: Session = Depends(get_db)):
    """Bucht den Bon auf den Shopfloor, alles oder nichts; ein zweites Mal antwortet
    mit dem ersten Einkauf (`schon_gebucht`)."""
    with begin_immediate(db):
        erg, posten = BonService(db).buchen(body)
    for p in posten:
        emit(
            event_type=INVENTORY_RESTOCKED,
            external_id=f"stock-entry:{p.id}",
            summary=f"{p.quantity} {p.unit} {p.product.name if p.product else f'product:{p.product_id}'} per Bon eingebucht",
            entity_ref=f"product:{p.product_id}",
            payload={"stock_entry_id": p.id, "product_id": p.product_id,
                     "quantity": p.quantity, "unit": p.unit,
                     "mhd": p.mhd.isoformat() if p.mhd else None, "location": None},
        )
    return erg


@router.get("/kuerzel")
def kuerzel_liste(kette: str | None = None, db: Session = Depends(get_db)):
    stmt = select(BonKuerzel).order_by(BonKuerzel.kette, BonKuerzel.kuerzel)
    if kette:
        stmt = stmt.where(BonKuerzel.kette == kette)
    return [
        {"id": k.id, "kette": k.kette, "kuerzel": k.kuerzel, "product_id": k.product_id,
         "product_name": k.product.name if k.product else None,
         "menge": k.menge, "einheit": k.einheit}
        for k in db.execute(stmt).scalars()
    ]


@router.delete("/kuerzel/{kuerzel_id}", status_code=204)
def kuerzel_vergessen(kuerzel_id: int, db: Session = Depends(get_db)):
    """Eine falsche Zuordnung vergessen; der naechste Bon fragt wieder."""
    k = db.execute(select(BonKuerzel).where(BonKuerzel.id == kuerzel_id)).scalar_one_or_none()
    if k is None:
        raise DomainError("Kürzel nicht gefunden", {"id": kuerzel_id})
    db.delete(k)
    db.commit()
