"""Immer im Haus: Essentials, faellige Packungen, Nachkauf (app/services/immer_im_haus.py).

Leser: die Web-Seite ``/immer-im-haus``, MealPrep (``/verplanen``) und ueber die
Einkaufsliste finanzen (``/nachkauf``).
"""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_db
from app.services.immer_im_haus import ImmerImHaus

router = APIRouter(prefix="/api/vorrat", tags=["vorrat"])


class PackungOut(BaseModel):
    id: int
    menge: float
    unit: str
    mhd: date | None
    verplanen_ab: date | None
    faellig: bool
    abgelaufen: bool
    angebrochen: bool


class EssentialOut(BaseModel):
    product_id: int
    product_name: str
    bereich: str
    product_foto: str | None
    min_stock: float
    max_stock: float | None
    unit: str
    bestand: float
    unter_minimum: bool
    posten: list[PackungOut]


class VerplanenOut(BaseModel):
    product_id: int
    product_name: str
    stock_entry_id: int
    menge: float
    unit: str
    mhd: date
    verplanen_ab: date


class NachkaufPositionOut(BaseModel):
    product_id: int
    product_name: str
    bereich: str
    menge: float
    unit: str
    am: date
    jetzt: bool
    euro: float | None


class NachkaufOut(BaseModel):
    tage: int
    bis: date
    positionen: list[NachkaufPositionOut]
    jetzt_eur: float
    demnaechst_eur: float
    demnaechst_mit_preis: int
    demnaechst_ohne_preis: int


@router.get("/immer-im-haus", response_model=list[EssentialOut])
def immer_im_haus(bereich: str | None = Query(None, max_length=20),
                  db: Session = Depends(get_db)):
    return ImmerImHaus(db).uebersicht(bereich)


@router.get("/verplanen", response_model=list[VerplanenOut])
def verplanen(tage: int = Query(0, ge=0, le=60),
              bereich: str | None = Query(None, max_length=20),
              db: Session = Depends(get_db)):
    return ImmerImHaus(db).verplanen(tage, bereich)


@router.get("/nachkauf", response_model=NachkaufOut)
def nachkauf(tage: int = Query(30, ge=1, le=120),
             bereich: str | None = Query(None, max_length=20),
             db: Session = Depends(get_db)):
    return ImmerImHaus(db).nachkauf(tage, bereich)
