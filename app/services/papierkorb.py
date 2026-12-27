"""Papierkorb des Lagers (seit 2026-11-21): ablegen und zurueckholen je Art.

Abgelegt wird in den vier Loeschwegen der Dienste (ProductService.delete,
StockService.delete_entry, ElectronicAssetService.delete, PlatzService.loeschen),
also fuer Web und App-Postausgang gleich. Was beim Zurueckholen nachzuziehen ist:

* **produkt**: kommt nur ohne Bestand weg, also nur die Zeile; Name und
  Strichcode muessen noch frei sein (eindeutig je Mandant), sonst 409.
* **posten**: samt seinen Verbrauchsbuchungen, falls die mitgingen. Gibt es das
  Produkt nicht mehr, kommt er nicht zurueck (409), ohne Produkt hat er keinen Sinn.
* **sache**: mit Kennung und Bildern. Ist ihr Platz inzwischen weg, kommt sie
  ohne Platz auf den Shopfloor statt auf eine tote Nummer.
* **platz**: nur leer loeschbar; was beim Loeschen den Platz verlor (leere
  Posten, abgegangene Sachen), bekommt ihn zurueck, sofern es noch keinen neuen hat.

Fotos bleiben auf der Platte, bis der Eintrag faellt (`fotos` in den Daten).
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import papierkorb_mechanik as korb
from app.domain import DomainError
from app.models import ConsumptionEvent, Papierkorb, Platz, Product, Sache, StockEntry


def _ablegen(db: Session, objekt, art: str, titel: str, **zusatz) -> None:
    korb.ablegen(db, Papierkorb, owner_sub=objekt.owner_sub, art=art, alte_id=objekt.id,
                 titel=titel, daten={"zeile": korb.zeile_als_dict(objekt), **zusatz})


def produkt_ablegen(db: Session, p: Product) -> None:
    _ablegen(db, p, "produkt", p.name, fotos=[p.foto] if p.foto else [])


def posten_ablegen(db: Session, e: StockEntry) -> None:
    name = e.product.name if e.product else f"Posten {e.id}"
    _ablegen(db, e, "posten", name,
             verbrauch=[korb.zeile_als_dict(c) for c in e.consumption_events])


def sache_ablegen(db: Session, s: Sache) -> None:
    _ablegen(db, s, "sache", f"{s.kennung} {s.name}".strip(), fotos=list(s.bilder.values()))


def platz_ablegen(db: Session, platz: Platz, posten_ids: list[int], sachen: list[tuple[int, str | None]]) -> None:
    _ablegen(db, platz, "platz", f"{platz.kennung} {platz.name}".strip(),
             posten=posten_ids, sachen=[[i, v] for i, v in sachen])


def wiederherstellen(db: Session, eintrag: Papierkorb) -> dict:
    """Legt die Zeile mit derselben Nummer wieder an. Gibt {art, id} zurueck."""
    daten = korb.daten_von(eintrag)
    zeile = dict(daten.get("zeile") or {})
    modell = {"produkt": Product, "posten": StockEntry, "sache": Sache, "platz": Platz}.get(eintrag.art)
    if modell is None:
        raise DomainError(f"Unbekannte Art {eintrag.art}", {})
    if db.get(modell, zeile.get("id")) is not None:
        raise DomainError("Das gibt es schon wieder", {"id": zeile.get("id")})

    if eintrag.art == "produkt":
        doppelt = db.execute(select(Product.id).where(
            (Product.name == zeile.get("name"))
            | ((Product.barcode == zeile.get("barcode")) & (Product.barcode.isnot(None)))
        ).limit(1)).first()
        if doppelt:
            raise DomainError("Ein Produkt mit diesem Namen oder Strichcode gibt es inzwischen", {})
    if eintrag.art == "posten" and db.get(Product, zeile.get("product_id")) is None:
        raise DomainError("Das Produkt dazu gibt es nicht mehr", {})
    if eintrag.art in ("sache", "posten") and zeile.get("platz_id") and db.get(Platz, zeile["platz_id"]) is None:
        zeile["platz_id"] = None
        if eintrag.art == "sache" and zeile.get("verbleib") == "eingelagert":
            zeile["verbleib"] = "shopfloor"
    if eintrag.art == "platz" and zeile.get("eltern_id") and db.get(Platz, zeile["eltern_id"]) is None:
        zeile["eltern_id"] = None

    objekt = korb.dict_als_zeile(modell, zeile)
    db.add(objekt)
    db.flush()

    if eintrag.art == "posten":
        for c in daten.get("verbrauch") or []:
            if db.get(ConsumptionEvent, c.get("id")) is None:
                db.add(korb.dict_als_zeile(ConsumptionEvent, c))
    if eintrag.art == "platz":
        for i in daten.get("posten") or []:
            e = db.get(StockEntry, i)
            if e is not None and e.platz_id is None:
                e.platz_id = objekt.id
        for i, verbleib in daten.get("sachen") or []:
            s = db.get(Sache, i)
            if s is not None and s.platz_id is None:
                s.platz_id = objekt.id
                if verbleib:
                    s.verbleib = verbleib
    db.delete(eintrag)
    db.flush()
    return {"art": eintrag.art, "id": objekt.id, "bereich": zeile.get("bereich")}


def fotos_von(eintrag: Papierkorb) -> list[str]:
    return [n for n in (korb.daten_von(eintrag).get("fotos") or []) if n]
