"""Papierkorb des Lagers (seit 2026-11-21): ansehen, zurueckholen, endgueltig.

Abgelegt wird in den Diensten (`app/services/papierkorb.py`), hier liegt nur der
Weg fuer Web und App. Die Mandantentrennung macht der globale Scope
(`app/tenant.py`, Papierkorb steht in TENANT_MODELS).
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import papierkorb_mechanik as korb
from app.db import SessionLocal, get_db
from app.domain import DomainError
from app.models import Papierkorb
from app.services import fotos, medien, papierkorb

router = APIRouter(prefix="/api/papierkorb", tags=["papierkorb"])


class PapierkorbOut(BaseModel):
    id: int
    art: str
    alte_id: str
    titel: str
    geloescht_am: datetime
    endgueltig_am: datetime


def _eintrag(db: Session, eintrag_id: int) -> Papierkorb:
    e = db.execute(select(Papierkorb).where(Papierkorb.id == eintrag_id)).scalar_one_or_none()
    if e is None:
        raise DomainError("Nicht im Papierkorb", {"id": eintrag_id})
    return e


@router.get("", response_model=list[PapierkorbOut])
def liste(db: Session = Depends(get_db)):
    zeilen = db.execute(select(Papierkorb).order_by(Papierkorb.geloescht_am.desc())).scalars().all()
    return [PapierkorbOut(id=z.id, art=z.art, alte_id=z.alte_id, titel=z.titel,
                          geloescht_am=z.geloescht_am, endgueltig_am=korb.frist_ende(z)) for z in zeilen]


@router.post("/{eintrag_id}/wiederherstellen")
def wiederherstellen(eintrag_id: int, db: Session = Depends(get_db)) -> dict:
    erg = papierkorb.wiederherstellen(db, _eintrag(db, eintrag_id))
    db.commit()
    if erg.get("bereich") == medien.BEREICH:
        medien.anstossen()
    return {"art": erg["art"], "id": erg["id"]}


@router.delete("/{eintrag_id}", status_code=204)
def endgueltig(eintrag_id: int, db: Session = Depends(get_db)) -> None:
    e = _eintrag(db, eintrag_id)
    namen = papierkorb.fotos_von(e)
    db.delete(e)
    db.commit()
    # Erst nach dem Commit, wie ueberall bei Fotos.
    for name in namen:
        fotos.loeschen(name)


def bereinigen() -> int:
    """Taeglicher Lauf ueber alle Mandanten (Start-Hook in main.py), samt Fotos."""
    with SessionLocal() as db:
        db.info["owner_sub"] = None
        namen = [n for e in korb.abgelaufene(db, Papierkorb) for n in papierkorb.fotos_von(e)]
        anzahl = korb.bereinigen(db, Papierkorb)
        db.commit()
    for name in namen:
        fotos.loeschen(name)
    return anzahl
