"""Letzter Preis je Einheit je Produkt, fuer die Kostenschaetzung der Einkaufsliste.

Owner 2026-11-01: "schonmal schaetzung, was es kosten wird, finanzen kann damit
planen". Die Einkaufsliste rechnet Menge mal Preis je Einheit; der Preis kommt
von hier, weil nur das Lager weiss, was zuletzt bezahlt wurde.

Grundlage ist der freiwillige Einzelpreis am Posten (Stufe 4: ``preis`` fuer
die ganze ``eingangsmenge``). Ein Gesamtbetrag am Einkauf wird bei Vorraeten
bewusst nicht verteilt (RICHTUNG.md, "Laeufe"), er taucht hier also nicht auf.
Ein Produkt ohne einen einzigen Posten mit Preis fehlt in der Antwort, statt
mit einem geratenen Wert zu erscheinen.

Preisvergleich Stufe 1 (Owner 2026-11-07): ``je_kette`` nennt zusaetzlich den
letzten Preis je Ladenkette, aus Posten, deren Einkauf eine Kette traegt. Die
Einkaufsliste nimmt daraus den Tiefstpreis und zeigt das Logo. Ein Posten ohne
Einkauf oder mit Freitext-Laden zaehlt nur fuer den letzten Preis oben.
"""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Einkauf, StockEntry
from app.services.preise import PreisAuswertung

router = APIRouter(tags=["preise"])


class KettenPreisOut(BaseModel):
    kette: str
    unit: str
    preis_je_einheit: float
    letzter_preis: float
    letzte_menge: float
    am: date


class PreisOut(BaseModel):
    product_id: int
    unit: str
    preis_je_einheit: float
    letzter_preis: float
    letzte_menge: float
    je_kette: list[KettenPreisOut] = []


@router.get("/api/preise", response_model=list[PreisOut])
def preise(db: Session = Depends(get_db)):
    posten = db.execute(
        select(StockEntry, Einkauf)
        .outerjoin(Einkauf, StockEntry.einkauf_id == Einkauf.id)
        .where(StockEntry.preis.is_not(None), StockEntry.preis > 0,
               StockEntry.eingangsmenge.is_not(None), StockEntry.eingangsmenge > 0)
        .order_by(StockEntry.created_at.desc(), StockEntry.id.desc())
    ).all()
    ergebnis: dict[int, PreisOut] = {}
    kette_gesehen: set[tuple[int, str]] = set()
    for p, einkauf in posten:
        je_einheit = round(p.preis / p.eingangsmenge, 6)
        if p.product_id not in ergebnis:
            ergebnis[p.product_id] = PreisOut(
                product_id=p.product_id, unit=p.unit, preis_je_einheit=je_einheit,
                letzter_preis=round(p.preis, 2), letzte_menge=p.eingangsmenge,
            )
        if einkauf is None or not einkauf.kette or (p.product_id, einkauf.kette) in kette_gesehen:
            continue
        kette_gesehen.add((p.product_id, einkauf.kette))
        ergebnis[p.product_id].je_kette.append(KettenPreisOut(
            kette=einkauf.kette, unit=p.unit, preis_je_einheit=je_einheit,
            letzter_preis=round(p.preis, 2), letzte_menge=p.eingangsmenge, am=einkauf.am,
        ))
    return list(ergebnis.values())


class MonatOut(BaseModel):
    monat: str
    ausgaben: float
    einkaeufe: int
    verlust: float
    erloese: float
    verkaeufe: int


class KetteAusgabenOut(BaseModel):
    kette: str
    ausgaben: float
    einkaeufe: int


class VerlustProduktOut(BaseModel):
    product_id: int
    product_name: str
    unit: str
    euro: float
    menge: float
    ereignisse: int


class PreisProduktOut(BaseModel):
    product_id: int
    product_name: str
    unit: str
    posten: int
    letzter: float
    tiefst: float
    hoechst: float
    mittel: float
    tiefste_kette: str | None = None


class ErloesOut(BaseModel):
    id: int
    name: str
    am: date | None
    erloes: float
    kaufpreis: float | None
    plattform: str | None


class PreisAuswertungOut(BaseModel):
    monate: list[MonatOut]
    ausgaben_gesamt: float
    verlust_gesamt: float
    erloese_gesamt: float
    einkaeufe_ohne_betrag: int
    aus_einzelpreisen: float
    verlust_ohne_preis: int
    je_kette: list[KetteAusgabenOut]
    verlust_je_produkt: list[VerlustProduktOut]
    preis_je_produkt: list[PreisProduktOut]
    erloese: list[ErloesOut]


@router.get("/api/preise/auswertung", response_model=PreisAuswertungOut)
def preis_auswertung(
    bereich: str | None = None,
    monate: int = Query(12, ge=1, le=36),
    db: Session = Depends(get_db),
):
    """Ausgaben je Monat und Kette, Verlust in Euro, Preis je Produkt, Erloese
    (Aufgabe 177). Regeln in app/services/preise.py."""
    return PreisAuswertung(db).auswerten(bereich=bereich, monate=monate)
