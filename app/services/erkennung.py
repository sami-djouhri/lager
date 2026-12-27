"""Welcher Film steckt hinter einem Strichcode? (seit 2026-11-11)

Owner 2026-11-11: „Wenn im SMDB drin, sollte er es auch erkennen“ und
„automatisch buchen“, sobald genau ein Werk passt (das Jahr muss stimmen, wenn
es bekannt ist). Was weder die eigene Tabelle noch UPCitemdb samt SMDB kennen,
wird **nicht erfasst**: die Disc kommt in den Konvolutkarton.

Reihenfolge, das Billigste und Sicherste zuerst:
1. die Tabelle `strichcode` mit Werk (eigene Buchungen, medien),
2. dieselbe Tabelle nach einem Abgleich mit medien (hoechstens stuendlich),
3. der Titel von UPCitemdb (je Strichcode nur einmal gefragt, dann gespeichert)
   und dazu genau ein Werk in medien mit diesem Titel.

Keine Sammelabfrage: gefragt wird je gescannter Disc, nie fuer den Bestand.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Strichcode
from app.services import medien
from app.services.barcode import BarcodeService

KONVOLUT = ("Diesen Strichcode kennt keine Quelle, und kein Werk passt dazu. "
            "Nicht erfassen: die Disc kommt in den Konvolutkarton.")
_ABGLEICH_TAKT = 3600
_letzter_abgleich: dict[str, float] = {}


OFFEN = "offen"
"""UPCitemdb gerade nicht erreichbar: weder erkannt noch unbekannt, der Lauf fragt wie bisher."""


@dataclass
class Vorschlag:
    """Die Quelle kennt den Titel, aber kein oder mehr als ein Werk passt: Klaeren mit Vorschlag."""
    titel: str


@dataclass
class Treffer:
    tt: str
    titel: str
    jahr: int | None
    quelle: str


def _falte(text: str | None) -> str:
    t = (text or "").lower().replace("&", "und")
    t = re.sub(r"[^\w]+", " ", t)
    return " ".join(t.split())


def merken(db: Session, code: str, quelle: str, tt: str | None = None,
           titel: str | None = None, jahr: int | None = None,
           haendlertitel: str | None = None) -> None:
    """Legt an oder ergaenzt; ein Werk wird nie durch „kein Werk“ ueberschrieben."""
    roh = (haendlertitel or "").strip()[:300] or None
    z = db.execute(select(Strichcode).where(Strichcode.code == code)).scalar_one_or_none()
    if z is None:
        db.add(Strichcode(code=code, tt=tt, titel=titel, jahr=jahr, quelle=quelle, haendlertitel=roh))
        return
    if tt and (z.tt != tt):
        z.tt, z.quelle = tt, quelle
    z.titel = titel or z.titel
    z.jahr = jahr or z.jahr
    z.haendlertitel = roh or z.haendlertitel
    z.geaendert_am = datetime.now(timezone.utc)


def haendlertitel(db: Session, code: str | None) -> str | None:
    """Was UPCitemdb zu diesem Strichcode nannte, falls je gefragt (seit 0018)."""
    if not code:
        return None
    z = _aus_tabelle(db, code)
    return z.haendlertitel if z is not None else None


def mit_medien_abgleichen(db: Session, owner: str, zwingend: bool = False) -> None:
    """Holt die Strichcodes der eigenen Stuecke aus medien (stuendlich, je Mandant)."""
    if not medien.offen(db):
        return
    if not zwingend and time.monotonic() - _letzter_abgleich.get(owner, -1e9) < _ABGLEICH_TAKT:
        return
    for z in medien.strichcodes():
        jahr = int(z["jahr"]) if (z.get("jahr") or "").isdigit() else None
        merken(db, z["code"], "medien", z["tt"], z.get("titel"), jahr)
    db.commit()
    _letzter_abgleich[owner] = time.monotonic()


def _aus_tabelle(db: Session, code: str) -> Strichcode | None:
    return db.execute(select(Strichcode).where(Strichcode.code == code)).scalar_one_or_none()


# Artikel am Anfang zaehlen nicht: UPCitemdb „The Edge of the Lake“, SMDB „Edge of the Lake“.
_ARTIKEL = re.compile(r"^(the|a|an|der|die|das|ein|eine|le|la|les|el|il) ")


def _kern(text: str | None) -> str:
    return _ARTIKEL.sub("", _falte(text))


def _varianten(titel: str) -> list[str]:
    """Haendlertitel, wie UPCitemdb sie am 2026-11-12 lieferte, auf den Filmtitel:
    „Der Hut Des Lotsen - Der Hut Des Lotsen“, „Sie Kommt Einfach Nicht Zurueck -
    (german Import) (uk Import)“, „Ein Sommer, Oder: Der Tag Am Grauen Meer By Chr...“.

    Zerlegt wird an „ - “ nur, wenn alle Teile gleich sind. „Sternenwind - Episode I“
    darf nie als „Sternenwind“ gesucht werden, sonst bucht ein eindeutiger Treffer
    still den falschen Film.
    """
    t = re.sub(r"\s*[\(\[][^\)\]]*[\)\]]", "", titel).strip()
    if t.endswith(("...", "…")):
        # Abgeschnitten, dahinter stand meist der Regisseur („By Chris Weitz“).
        t = re.sub(r"\s+by\s+\S.*$", "", t.rstrip(" .…"), flags=re.IGNORECASE)
    t = t.strip(" -–:,|/")
    teile = [x.strip(" -–:,|/") for x in re.split(r"\s+[-–|]\s+", t)]
    if len(teile) > 1 and len({_kern(x) for x in teile}) == 1:
        t = teile[0]
    aus = [titel, t]
    ohne_artikel = _ARTIKEL.sub("", t.lower())
    if ohne_artikel != t.lower():
        aus.append(t[len(t) - len(ohne_artikel):])
    return list(dict.fromkeys(x for x in aus if _kern(x)))


def _werk_zum_titel(titel: str, jahr: int | None) -> Treffer | None:
    """Genau ein Werk mit diesem Titel (Katalog oder Werk-Vault), sonst keins.
    Verglichen wird der ganze Titel ohne Artikel, nie ein Teil davon."""
    varianten = _varianten(titel)
    gesucht = {_kern(v) for v in varianten}
    kandidaten = {}
    for v in varianten:
        for t in medien.titel_suchen(v, werke=True):
            if not t.get("tt") or _kern(t.get("titel")) not in gesucht:
                continue
            j = int(t["jahr"]) if str(t.get("jahr") or "").isdigit() else None
            if jahr and j and abs(j - jahr) > 1:
                continue
            kandidaten[t["tt"]] = Treffer(t["tt"], t["titel"], j, "upcitemdb")
    return next(iter(kandidaten.values())) if len(kandidaten) == 1 else None


async def film(db: Session, code: str, owner: str, lauf: bool = True) -> Treffer | Vorschlag | str | None:
    """Das Werk zum Strichcode; [Vorschlag] (Titel bekannt, Werk unklar: Klaeren);
    `None` (keine Quelle kennt ihn: nicht erfassen); [OFFEN] (Quelle gerade weg
    oder gedrosselt). `lauf=False`: Nachtrag im Hintergrund, laesst dem Lauf Vorrang."""
    z = _aus_tabelle(db, code)
    if z is None or not z.tt:
        mit_medien_abgleichen(db, owner)
        z = _aus_tabelle(db, code)
    if z is not None and z.tt:
        return Treffer(z.tt, z.titel or "", z.jahr, z.quelle)
    titel, jahr = (z.titel, z.jahr) if z is not None else (None, None)
    if z is None:
        stand, upc = await BarcodeService().film_nachschlagen(code, lauf=lauf)
        if stand == "fehler":
            return OFFEN
        titel, jahr = (upc["name"], upc.get("jahr")) if upc else (None, None)
        merken(db, code, "upcitemdb", None, titel, jahr, upc.get("roh") if upc else None)
        db.commit()
    if not titel:
        return None
    treffer = _werk_zum_titel(titel, jahr)
    if treffer is None:
        return Vorschlag(titel)
    merken(db, code, "upcitemdb", treffer.tt, treffer.titel, treffer.jahr)
    db.commit()
    return treffer
