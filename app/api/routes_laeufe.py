"""Einbuchen- und Lagern-Lauf, Einkauf, Fotos an Sachen (Stufe 4).

Die Regeln stehen in `app/services/laeufe.py`; hier wird nur geformt.
"""

from __future__ import annotations

import time
from collections.abc import Callable

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.api.routes_electronics import _asset_out
from app.api.routes_plaetze import _platz_out, _posten_ding, _sache_ding
from app.api.routes_stock import _entry_out
from app.db import get_db
from app.domain import DomainError
from app.events import INVENTORY_RESTOCKED, emit
from app.models import Einkauf, Sache
from app.schemas import (
    AbschlussIn,
    AuswahlEinlagernIn,
    AuswahlEinlagernOut,
    EinbuchenIn,
    EinbuchenOut,
    EinkaufOut,
    ElectronicAssetOut,
    LagernIn,
    LagernOut,
    TitelTrefferOut,
    VorschlagOut,
    ZuruecknehmenIn,
    ZuruecknehmenOut,
)
from app.services import erkennung, fotos, medien
from app.services.barcode import BarcodeService, angaben_aus_haendlertitel, medium_aus_haendlertitel
from app.services.laeufe import LaufService, herkunft_vorschlaege
from app.services.plaetze import PlatzService, ortstext, protokolliere
from app.services.sachen import isbn13, ist_strichcode

router = APIRouter(tags=["laeufe"])


@router.post("/api/laeufe/einbuchen", response_model=EinbuchenOut)
async def einbuchen(body: EinbuchenIn, db: Session = Depends(get_db)):
    return await einbuchen_ausfuehren(body, db)


async def einbuchen_ausfuehren(body: EinbuchenIn, db: Session,
                               vor_commit: Callable[[], None] | None = None) -> EinbuchenOut:
    """`vor_commit` haengt den Schritt aus dem Postausgang in dieselbe
    Transaktion wie die Buchung (`routes_schritte.py`): beides oder keins."""
    vorschlag: str | None = None
    disc_offen = False
    if _film_erkennen(body, db):
        erkannt = await erkennung.film(db, body.code.strip(), db.info.get("owner_sub") or "")
        if isinstance(erkannt, erkennung.Treffer):
            body = body.model_copy(update={"name": erkannt.titel, "tt": erkannt.tt})
        elif isinstance(erkannt, erkennung.Vorschlag):
            vorschlag = erkannt.titel
        elif erkannt == erkennung.OFFEN:
            disc_offen = True
        elif erkannt is None:
            if vor_commit:
                vor_commit()
            db.commit()
            return EinbuchenOut(art="name_fehlt", code=body.code.strip(), hinweis=erkennung.KONVOLUT,
                                werk_waehlen=True, konvolut=True)
    body = _angaben_vorbelegen(body, db)
    erg = await run_in_threadpool(LaufService(db, disc_offen=disc_offen).einbuchen, body)
    if vor_commit:
        vor_commit()
    db.commit()
    art = erg["art"]
    sache = erg.get("sache")
    if art == "neu" and sache is not None and sache.barcode and body.tt:
        # Gelernt: dieser Strichcode ist dieses Werk (auch fuers Telefon im Keller).
        erkennung.merken(db, sache.barcode, "buchung", body.tt, sache.name, haendlertitel=body.haendlertitel)
        db.commit()
    aus = EinbuchenOut(art=art, code=erg.get("code"),
                       produkt_neu=erg.get("produkt_neu", False),
                       anderer_bereich=erg.get("anderer_bereich"),
                       hinweis=erg.get("hinweis"), werk_waehlen=erg.get("werk_waehlen", False))
    if erg.get("posten") is not None:
        posten = erg["posten"]
        db.refresh(posten)
        aus.posten = _entry_out(posten)
        emit(
            event_type=INVENTORY_RESTOCKED,
            external_id=f"stock-entry:{posten.id}",
            summary=f"{posten.quantity} {posten.unit} {aus.posten.product_name} eingebucht",
            entity_ref=f"product:{posten.product_id}",
            payload={"stock_entry_id": posten.id, "product_id": posten.product_id,
                     "quantity": posten.quantity, "unit": posten.unit,
                     "mhd": posten.mhd.isoformat() if posten.mhd else None,
                     "location": ortstext(posten.platz)},
        )
    if erg.get("sache") is not None:
        db.refresh(erg["sache"])
        aus.sache = _asset_out(erg["sache"])
    aus.vorhanden = [_asset_out(s) for s in erg.get("vorhanden", [])]
    aus.titel_offen = bool(erg.get("titel_offen"))
    if erg.get("sache") is not None and erg["sache"].bereich == medien.BEREICH \
            and art == "neu":
        medien.anstossen()
    if art == "menge_fehlt":
        p = erg["produkt"]
        aus.produkt_id, aus.produkt_name, aus.produkt_einheit = p.id, p.name, p.default_unit
    # Nur fuer Vorraete und nur fuer einen echten Strichcode: OpenFoodFacts
    # kennt Lebensmittel und Drogerie, keine Seriennummern. Ein Ausfall dort
    # ist kein Fehler des Laufs, dann fehlt nur der Vorschlag.
    # Nie fuer eine ISBN: die hat medien schon bei DNB und Open Library gesucht,
    # UPCitemdb kennt Buecher nicht, und jede Abfrage nach draussen nennt einen Titel.
    if art == "name_fehlt" and aus.code and ist_strichcode(aus.code) and not isbn13(aus.code):
        from app.bereiche import NACH_SCHLUESSEL, VORRAT
        if NACH_SCHLUESSEL[body.bereich].bauart == VORRAT:
            treffer = await BarcodeService().lookup(aus.code)
            if treffer:
                aus.vorschlag = VorschlagOut(name=treffer["name"], category=treffer.get("category"),
                                             quelle="OpenFoodFacts")
        elif body.bereich == medien.BEREICH and vorschlag:
            # Die Erkennung kennt den Titel schon (UPCitemdb, gespeichert), nur das Werk ist unklar.
            aus.vorschlag = VorschlagOut(name=vorschlag, category=None, quelle="UPCitemdb")
        elif body.bereich == medien.BEREICH:
            treffer = await BarcodeService().lookup_film(aus.code)
            if treffer:
                aus.vorschlag = VorschlagOut(name=treffer["name"], category=None, quelle="UPCitemdb")
    return aus


def _angaben_vorbelegen(body: EinbuchenIn, db: Session) -> EinbuchenIn:
    """Staffel, Edition und Discs aus dem Haendlertitel, soweit der Lauf sie nicht
    selbst nennt (Owner 2026-11-13: „moeglichst automatisch“, er korrigiert).
    Gefragt wird dafuer niemand: nur was zu diesem Strichcode schon gespeichert ist
    oder was das Telefon im Keller selbst erfragt hat."""
    code = (body.code or "").strip()
    if body.bereich != medien.BEREICH or not code or not ist_strichcode(code) or isbn13(code):
        return body
    roh = body.haendlertitel or erkennung.haendlertitel(db, code)
    angaben = {k: v for k, v in angaben_aus_haendlertitel(roh).items() if not getattr(body, k)}
    # Das Medium nur, wenn der Durchgang „Automatisch“ steht; eine Wahl im Lauf gewinnt.
    medium = None if body.medium else medium_aus_haendlertitel(roh)
    if medium:
        angaben["medium"] = medium
    return body.model_copy(update=angaben) if angaben else body


def _film_erkennen(body: EinbuchenIn, db: Session) -> bool:
    """Nur der nackte Scan einer Disc im eigenen medien-Konto: kein Name, kein Werk,
    keine Bestaetigung, keine ISBN, und das Lager kennt den Strichcode noch nicht
    (dann fragt der Lauf „schon da, noch eins?“)."""
    code = (body.code or "").strip()
    if body.bereich != medien.BEREICH or not medien.offen(db) or not code:
        return False
    if not ist_strichcode(code) or isbn13(code) or body.name or body.tt or body.titel_id or body.bestaetigt:
        return False
    vorhanden = db.execute(select(Sache.id).where(Sache.bereich == medien.BEREICH, Sache.barcode == code,
                                                  Sache.im_bestand()).limit(1)).first()
    return vorhanden is None


@router.post("/api/laeufe/abschluss", response_model=EinkaufOut | None)
def abschluss(body: AbschlussIn, db: Session = Depends(get_db)):
    return abschluss_ausfuehren(body, db)


def abschluss_ausfuehren(body: AbschlussIn, db: Session,
                         vor_commit: Callable[[], None] | None = None) -> EinkaufOut | None:
    einkauf, zahlen = LaufService(db).abschliessen(body)
    if vor_commit:
        vor_commit()
    db.commit()
    if body.bereich == medien.BEREICH and einkauf is not None:
        medien.anstossen()  # der Einstand gehoert in den Spiegel
    if einkauf is None:
        return None
    return EinkaufOut(id=einkauf.id, bereich=einkauf.bereich, am=einkauf.am,
                      laden=einkauf.laden, kette=einkauf.kette, gesamt=einkauf.gesamt,
                      **zahlen)


@router.get("/api/herkunft", response_model=list[str])
def herkunft(bereich: str, db: Session = Depends(get_db)):
    """Bisherige Angaben zu „Woher“ (Sachen und Filme), fuer die Vorschlags-Chips."""
    return herkunft_vorschlaege(db, bereich)


@router.get("/api/einkaeufe", response_model=list[EinkaufOut])
def einkaeufe(bereich: str | None = None, limit: int = 50, db: Session = Depends(get_db)):
    stmt = select(Einkauf).order_by(Einkauf.am.desc(), Einkauf.id.desc()).limit(min(limit, 500))
    if bereich:
        stmt = stmt.where(Einkauf.bereich == bereich)
    return [EinkaufOut(id=e.id, bereich=e.bereich, am=e.am, laden=e.laden, kette=e.kette,
                       gesamt=e.gesamt)
            for e in db.execute(stmt).scalars()]


@router.post("/api/laeufe/lagern", response_model=LagernOut)
def lagern(body: LagernIn, db: Session = Depends(get_db)):
    return lagern_ausfuehren(body, db)


def lagern_ausfuehren(body: LagernIn, db: Session,
                      vor_commit: Callable[[], None] | None = None) -> LagernOut:
    erg = LaufService(db).lagern(body)
    if vor_commit:
        vor_commit()
    db.commit()
    aus = LagernOut(art=erg["art"], hinweis=erg.get("hinweis"),
                    vorher_pfad=erg.get("vorher_pfad", ""),
                    mhds=erg.get("mhds", []), zustaende=erg.get("zustaende", []),
                    gruende=erg.get("gruende", []), bereich=erg.get("bereich"),
                    vorher_platz_id=erg.get("vorher_platz_id"),
                    vorher_verbleib=erg.get("vorher_verbleib"),
                    vorher_grund=erg.get("vorher_grund"))
    if erg.get("platz") is not None:
        aus.platz = _platz_out(erg["platz"], PlatzService(db).belegung())
    if erg.get("posten") is not None:
        db.refresh(erg["posten"])
        aus.ding = _posten_ding(erg["posten"])
    if erg.get("sache") is not None:
        db.refresh(erg["sache"])
        aus.ding = _sache_ding(erg["sache"])
        if erg["sache"].bereich == medien.BEREICH:
            medien.anstossen()
    return aus


@router.post("/api/laeufe/lagern/auswahl", response_model=AuswahlEinlagernOut)
def lagern_auswahl(body: AuswahlEinlagernIn, db: Session = Depends(get_db)):
    """Shopfloor-Auswahl in ein Fach, ohne Scan; je Ding eine Quittungszeile."""
    ziel, gebucht = LaufService(db).auswahl_einlagern(body.platz_id, body.posten, body.sachen)
    db.commit()
    zeilen: list[LagernOut] = []
    film = False
    for erg in gebucht:
        ding = erg.get("posten") or erg.get("sache")
        db.refresh(ding)
        if erg.get("sache") is not None:
            film = film or ding.bereich == medien.BEREICH
        zeilen.append(LagernOut(
            art="gebucht", vorher_pfad=erg.get("vorher_pfad", ""),
            ding=_posten_ding(ding) if erg.get("posten") is not None else _sache_ding(ding),
            vorher_platz_id=erg.get("vorher_platz_id"), vorher_verbleib=erg.get("vorher_verbleib"),
            vorher_grund=erg.get("vorher_grund")))
    if film:
        medien.anstossen()
    return AuswahlEinlagernOut(platz=_platz_out(ziel, PlatzService(db).belegung()), gebucht=zeilen)


@router.post("/api/laeufe/einbuchen/zuruecknehmen", response_model=ZuruecknehmenOut)
def einbuchen_zuruecknehmen(body: ZuruecknehmenIn, db: Session = Depends(get_db)):
    text, bilder, bereich = LaufService(db).einbuchen_zuruecknehmen(body)
    db.commit()
    # Erst nach dem Commit, der die Zeile nimmt (wie beim Loeschen einer Sache).
    for name in bilder:
        fotos.loeschen(name)
    if bereich == medien.BEREICH:
        medien.anstossen()
    return ZuruecknehmenOut(text=text)


@router.post("/api/laeufe/lagern/zuruecknehmen", response_model=ZuruecknehmenOut)
def lagern_zuruecknehmen(body: ZuruecknehmenIn, db: Session = Depends(get_db)):
    erg = LaufService(db).lagern_zuruecknehmen(body)
    db.commit()
    if erg.get("posten") is not None:
        db.refresh(erg["posten"])
        ding = _posten_ding(erg["posten"])
    else:
        db.refresh(erg["sache"])
        ding = _sache_ding(erg["sache"])
        if erg["sache"].bereich == medien.BEREICH:
            medien.anstossen()
    return ZuruecknehmenOut(text=f"{ding.name} zurückgenommen", ding=ding)


# ---------- Fotos an Sachen ----------

def _sache(db: Session, sache_id: int) -> Sache:
    sache = db.execute(select(Sache).where(Sache.id == sache_id)).scalar_one_or_none()
    if sache is None:
        raise DomainError("Sache nicht gefunden", {"sache_id": sache_id})
    return sache


def _platz(sache: Sache, platz: str) -> str:
    if platz not in dict(fotos.plaetze_von(sache)):
        raise DomainError(f"Unbekannter Bildplatz „{platz}“",
                          {"erlaubt": [p for p, _ in fotos.plaetze_von(sache)]})
    return platz


@router.post("/api/sachen/{sache_id}/foto", response_model=ElectronicAssetOut)
async def foto_hochladen(sache_id: int, request: Request, platz: str = "vorne",
                         db: Session = Depends(get_db)):
    """Das Foto als rohes JPEG im Koerper (kein multipart, die Oberflaeche
    verkleinert ohnehin selbst und hat damit schon ein Blob).

    `platz` waehlt den Bildplatz (`fotos.BILDPLAETZE`); ein neues Foto am
    selben Platz ersetzt das alte. Ohne Angabe ist es das Vorschaubild, so wie
    Lager-Apps vor 0.13 es schicken.
    """
    # Erst die angekuendigte Laenge, dann lesen: der Dienst hat 256 MB.
    angekuendigt = request.headers.get("content-length")
    if angekuendigt and angekuendigt.isdigit() and int(angekuendigt) > fotos.MAX_BYTES:
        raise DomainError(f"Bild zu groß ({int(angekuendigt) // 1024} KB, "
                          f"erlaubt {fotos.MAX_BYTES // 1024} KB)", {})
    return foto_speichern(db, sache_id, platz, await request.body())


def foto_speichern(db: Session, sache_id: int, platz: str, rohdaten: bytes,
                   vor_commit: Callable[[], None] | None = None) -> ElectronicAssetOut:
    """Gemeinsam fuer die Route und den Postausgang (`vor_commit` wie im Lauf)."""
    try:
        fotos.pruefen(rohdaten)
    except fotos.UngueltigesBild as fehler:
        raise DomainError(str(fehler), {}) from fehler
    sache = _sache(db, sache_id)
    _platz(sache, platz)
    alt = sache.bilder.get(platz)
    name = fotos.speichern(sache.id, rohdaten, int(time.time() * 1000))
    sache.bild_setzen(platz, name)
    protokolliere(db, "sache", sache.id, "foto" if platz == "vorne" else f"bild_{platz}", alt, name)
    try:
        if vor_commit:
            vor_commit()
        db.commit()
    except Exception:
        fotos.loeschen(name)
        raise
    # Das alte Bild erst nach dem Festschreiben wegwerfen.
    if alt and alt != name:
        fotos.loeschen(alt)
    if sache.bereich == medien.BEREICH:
        medien.anstossen()
    db.refresh(sache)
    return _asset_out(sache)


@router.get("/api/sachen/{sache_id}/foto")
def foto_zeigen(sache_id: int, platz: str = "vorne", db: Session = Depends(get_db)):
    sache = _sache(db, sache_id)
    pfad = fotos.datei(sache.bilder.get(_platz(sache, platz)))
    if not pfad:
        raise DomainError("Kein Foto", {"sache_id": sache_id, "platz": platz})
    return FileResponse(pfad, media_type="image/jpeg", headers={
        "X-Content-Type-Options": "nosniff",
        # Der Name wechselt mit jedem Bild; `private`, weil ein Foto Besitz zeigt.
        "Cache-Control": "private, max-age=604800",
    })


@router.delete("/api/sachen/{sache_id}/foto", status_code=204)
def foto_entfernen(sache_id: int, platz: str = "vorne", db: Session = Depends(get_db)):
    sache = _sache(db, sache_id)
    alt = sache.bilder.get(_platz(sache, platz))
    if alt:
        protokolliere(db, "sache", sache.id, "foto" if platz == "vorne" else f"bild_{platz}", alt, None)
        sache.bild_setzen(platz, None)
        db.commit()
        fotos.loeschen(alt)
        if sache.bereich == medien.BEREICH:
            medien.anstossen()
    return Response(status_code=204)


@router.get("/api/medien/titel", response_model=list[TitelTrefferOut])
def medien_titel(q: str, werke: bool = False, db: Session = Depends(get_db)):
    """Titelsuche im medien-Katalog fuer den Einbuch-Lauf (der Browser erreicht
    medien nicht mit dem Schluessel des Lagers, deshalb geht es hier durch).
    Mit `werke=1` auch Werke aus dem Werk-Vault (`id` leer, `tt` gesetzt)."""
    medien.pruefe_offen(db)
    return [TitelTrefferOut(**{k: t.get(k) for k in ("id", "tt", "titel", "medientyp", "jahr")})
            for t in medien.titel_suchen(q, werke=werke)]
