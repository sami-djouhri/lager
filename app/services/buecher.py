"""Das Buecherregal: welche physischen Buecher im Haus sind und wo sie stehen.

Owner 2026-11-15. Die
Aufteilung bleibt wie bei den Filmen: medien fuehrt den Titel (Autor, Jahr,
Verlag, Auflage, ISBN), das Lager das Stueck (Fach, Einband, Zustand). Die
Metadaten kommen deshalb live aus medien (`GET /api/lager/buecher`, ein Aufruf
fuer das ganze Regal, im Haus); eine Kopie hier liefe auseinander.

Ist medien aus, steht das Regal trotzdem da: mit dem Namen, den das Stueck
traegt, und `medien_aus`, statt einer leeren Seite.
Ein Buch ist ein Stueck im Bereich Filme & Medien mit Medium „Buch“ oder einem
Buch-Medientyp. Reihen und Baende kennt medien nicht; die kommen erst mit der
SMDB (DNB-Abzug, Felder `reihe`/`band`).
"""

from __future__ import annotations

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.domain import DomainError
from app.models import Sache
from app.services import medien
from app.services.plaetze import pfad
from app.services.sachen import isbn13

BUCHTYPEN = ("Buch", "eBook", "Hörbuch")


def nachname(autor: str | None) -> str:
    """„Eco, Umberto“ und „Umberto Eco“ sortieren beide unter Eco."""
    erster = (autor or "").split(";")[0].strip()
    if not erster:
        return ""
    if "," in erster:
        return erster.split(",")[0].strip()
    return erster.split()[-1]


def regal(db: Session) -> dict:
    medien.pruefe_offen(db)
    stuecke = db.execute(
        select(Sache).where(Sache.bereich == medien.BEREICH, Sache.im_bestand(),
                            or_(Sache.medium == "Buch", Sache.medientyp.in_(BUCHTYPEN)))
        .order_by(Sache.id)).scalars().all()
    meta: dict[int, dict] = {}
    medien_aus = False
    if stuecke:
        try:
            meta = {int(t["id"]): t for t in medien.buecher_holen()}
        except DomainError:
            # Auch ein gesperrter Tresor in medien (423) oder eine alte medien-Fassung
            # ohne die Route: das Regal steht dann mit den Namen der Stuecke da.
            medien_aus = True
    je_titel: dict[int, int] = {}
    for s in stuecke:
        if s.titel_id is not None:
            je_titel[s.titel_id] = je_titel.get(s.titel_id, 0) + 1
    buecher = []
    for s in stuecke:
        m = meta.get(s.titel_id or -1, {})
        autor = m.get("autor") or None
        buecher.append({
            "id": s.id, "kennung": s.kennung, "titel": m.get("titel") or s.name,
            "titel_id": s.titel_id, "titel_offen": s.titel_id is None,
            "autor": autor, "autor_sortiert": nachname(autor) or None,
            "jahr": m.get("jahr"), "verlag": m.get("verlag"), "auflage": m.get("auflage"),
            "isbn": m.get("isbn") or isbn13(s.barcode or "") or None,
            "einband": s.einband, "zustand": s.condition, "teil": s.teil,
            "platz_id": s.platz_id, "platz_pfad": pfad(s.platz) or None,
            "verbleib": s.verbleib, "shopfloor_grund": s.shopfloor_grund,
            "exemplare": je_titel.get(s.titel_id, 1) if s.titel_id is not None else 1,
            # Aus dem Abgleich in medien: liegt der Titel auch digital vor.
            "digital": bool(m.get("digital")),
            "eingebucht": s.purchase_date.isoformat() if s.purchase_date else None,
        })
    return {
        "anzahl": len(buecher),
        "titel": len(je_titel) + sum(1 for b in buecher if b["titel_offen"]),
        "ohne_platz": sum(1 for b in buecher if b["platz_id"] is None),
        "titel_offen": sum(1 for b in buecher if b["titel_offen"]),
        "medien_aus": medien_aus,
        "buecher": buecher,
    }
