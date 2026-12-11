"""Der Verlauf einer Sache, lesbar gemacht (seit 2026-11-21).

`verlauf` haelt seit Stufe 3 jede Aenderung Feld fuer Feld als Rohtext
(`plaetze.protokolliere`). Gezeigt wurde er nirgends. Hier wird daraus eine
Liste, die ein Mensch liest: „Platz: Keller › Regal A → Dachboden“.

Ein Platz im Verlauf ist eine Nummer. Ein inzwischen geloeschter Platz steht
dann nicht mehr in der Tabelle; er wird mit seiner Kennung aus dem eigenen
Loeschvermerk genannt, sonst als „gelöschter Platz“, nie als nackte Zahl.
Fotos stehen als Dateinamen im Verlauf; gezeigt wird nur „neu“/„entfernt“,
der Dateiname sagt einem Menschen nichts.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import SHOPFLOOR_GRUENDE, ABGAENGE, Platz, Verlauf
from app.services.plaetze import pfad

WAS = {
    "angelegt": "Angelegt", "platz_id": "Platz", "verbleib": "Verbleib",
    "shopfloor_grund": "Grund", "abgang": "Abgang", "name": "Name", "titel_id": "Titel",
    "foto": "Foto", "discs": "Discs", "marktdienst": "Marktdienst",
    "category": "Kategorie", "purchase_price": "Kaufpreis", "purchase_date": "Gekauft am",
    "estimated_resale_value": "Geschätzter Wert", "warranty_end": "Garantie bis",
    "teil": "Teil", "edition": "Edition", "einband": "Einband", "medium": "Medium",
}
VERBLEIB = {"eingelagert": "eingelagert", "shopfloor": "draußen", "vermisst": "vermisst"}
EURO_FELDER = ("purchase_price", "estimated_resale_value")


def _euro(text: str | None) -> str | None:
    if text is None:
        return None
    try:
        return f"{float(text):.2f} €".replace(".", ",")
    except ValueError:
        return text


def eintraege(db: Session, sache_id: int, grenze: int = 200) -> list[dict]:
    zeilen = db.execute(
        select(Verlauf).where(Verlauf.ziel == "sache", Verlauf.ziel_id == sache_id)
        .order_by(Verlauf.am.desc(), Verlauf.id.desc()).limit(grenze)
    ).scalars().all()
    platz_ids = {int(w) for z in zeilen if z.feld == "platz_id" for w in (z.alt, z.neu)
                 if w is not None and w.isdigit()}
    plaetze = {p.id: p for p in db.execute(select(Platz).where(Platz.id.in_(platz_ids))).scalars()} \
        if platz_ids else {}
    geloescht: dict[int, str] = {}
    fehlen = platz_ids - set(plaetze)
    if fehlen:
        for z in db.execute(select(Verlauf).where(
                Verlauf.ziel == "platz", Verlauf.feld == "geloescht", Verlauf.ziel_id.in_(fehlen))).scalars():
            geloescht[z.ziel_id] = z.alt or ""

    def platz(w: str | None) -> str | None:
        if w is None:
            return "kein Platz"
        if not w.isdigit():
            return w
        p = plaetze.get(int(w))
        if p is not None:
            return f"{p.kennung} {pfad(p)}"
        k = geloescht.get(int(w))
        return f"{k} (gelöscht)" if k else "gelöschter Platz"

    def wert(feld: str, w: str | None) -> str | None:
        if feld == "platz_id":
            return platz(w)
        if w is None:
            return None
        if feld == "verbleib":
            return VERBLEIB.get(w, w)
        if feld == "shopfloor_grund":
            return SHOPFLOOR_GRUENDE.get(w, w)
        if feld == "abgang":
            return ABGAENGE.get(w, w)
        if feld in EURO_FELDER:
            return _euro(w)
        return w

    aus: list[dict] = []
    for z in zeilen:
        if z.feld == "foto" or z.feld.startswith("bild_"):
            name = "Foto" if z.feld == "foto" else f"Bild {z.feld[5:]}"
            aus.append({"am": z.am, "feld": z.feld, "was": name, "alt": None,
                        "neu": "entfernt" if z.neu is None else ("ersetzt" if z.alt else "neu")})
            continue
        aus.append({"am": z.am, "feld": z.feld, "was": WAS.get(z.feld, z.feld),
                    "alt": wert(z.feld, z.alt), "neu": wert(z.feld, z.neu)})
    return aus
