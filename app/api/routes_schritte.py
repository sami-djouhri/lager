"""Postausgang der Lager-App: Buchungen aus dem Keller, genau einmal (seit 2026-11-11).

Owner 2026-11-11: „DVDs sind im Keller, die Verbindung bricht ab. Einbuchen soll
unten gehen, oben dann Sync.“ Die App merkt sich jeden Scan mit einer eigenen
Kennung und schickt ihn hierher, sobald der Dienst erreichbar ist.

Genau einmal: die Zeile `schritt` entsteht in **derselben** Transaktion wie
die Buchung (`vor_commit` in `routes_laeufe.py`). Reisst die Verbindung zwischen
Commit und Antwort, findet das zweite Senden die Zeile und bekommt die erste
Antwort zurueck, statt die Nudeln ein zweites Mal zu buchen.

Ein Ausfall von medien ist kein Fehler des Schritts: 503, die App sendet
spaeter erneut. Nur eine fachliche Ablehnung (Etikett im Einbuchen, unbekannter
Grund) wird als `fehler` gespeichert, sonst blockierte sie den Postausgang.

Rueckfragen (`name_fehlt`, `bekannt`, `welches` …) bleiben als `klaeren` stehen
und werden in der App oder im Web beantwortet (`/antwort`) oder verworfen.
Ein Abschluss (Woher, Betrag) wartet, bis alle Scans seines Laufs entschieden sind.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
import time
from typing import Any

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.routes_laeufe import abschluss_ausfuehren, einbuchen_ausfuehren, lagern_ausfuehren
from app.config import settings
from app.db import get_db
from app.domain import DomainError
from app.models import Schritt, Strichcode
from app.schemas import (
    SCHRITT_ARTEN,
    AbschlussIn,
    EinbuchenIn,
    LagernIn,
    SchrittAntwortIn,
    SchrittIn,
    PostausgangStandIn,
    SchrittOut,
    StrichcodeOut,
)
from app.services import erkennung, medien, schritt_aktionen

router = APIRouter(tags=["schritte"])

# Was eine Rueckfrage ist und was erledigt ist, je Antwort-Art des Laufs.
_KLAEREN = {"einbuchen": {"name_fehlt", "menge_fehlt", "bekannt"},
            "lagern": {"welches", "grund_fehlt"}}
_ERLEDIGT = {"einbuchen": {"neu", "mehr", "wiedergesehen"},
             "lagern": {"gebucht", "platz"}}
# Teil 3: die uebrigen Aktionen kennen nur gebucht oder Konflikt (`schritt_aktionen`).
for _art in schritt_aktionen.AKTIONEN:
    _KLAEREN[_art], _ERLEDIGT[_art] = {"konflikt"}, {"gebucht"}
# Felder, die eine Antwort aus „Klaeren“ in die Anfrage schreiben darf.
_ANTWORT_FELDER = {
    "einbuchen": {"name", "bestaetigt", "menge", "einheit", "titel_id", "katalogtitel", "tt",
                  "kategorie", "mhd", "preis", "medium"},
    "lagern": {"mhd", "ohne_mhd", "zustand", "grund"},
    **{_art: {"trotzdem"} for _art in schritt_aktionen.AKTIONEN},
}
OFFEN = ("klaeren", "fehler", "wartet", "laeuft")
# Steht ein Schritt so lange auf `laeuft`, ist der Dienst waehrend der Buchung gestorben.
_LAEUFT_HOECHSTENS = timedelta(minutes=2)


def _jetzt() -> datetime:
    return datetime.now(timezone.utc)


def _out(s: Schritt) -> SchrittOut:
    return SchrittOut(schluessel=s.schluessel, art=s.art, status=s.status, anfrage=s.anfrage,
                      antwort=s.antwort, meldung=s.meldung, gescannt_am=s.gescannt_am,
                      geaendert_am=s.geaendert_am)


def _per_schluessel(db: Session, schluessel: str) -> Schritt | None:
    return db.execute(select(Schritt).where(Schritt.schluessel == schluessel)).scalar_one_or_none()


def _owner(db: Session) -> str:
    return db.info.get("owner_sub") or settings.DEFAULT_OWNER_SUB


def _voruebergehend(fehler: DomainError) -> bool:
    if isinstance(fehler, medien.NichtErreichbar) or (fehler.details or {}).get("spaeter"):
        return True
    status = (fehler.details or {}).get("status")
    return isinstance(status, int) and status >= 500


def _status_aus(art: str, antwort: dict | None) -> tuple[str, str | None]:
    if art == "abschluss":
        return "erledigt", None
    was = (antwort or {}).get("art", "")
    if was in _ERLEDIGT[art]:
        return "erledigt", None
    if was in _KLAEREN[art]:
        return "klaeren", None
    return "fehler", (antwort or {}).get("hinweis") or f"Nichts gebucht ({was or 'ohne Antwort'})."


def _schritt_ergebnisse(db: Session, schluessel: list[str]) -> list[Schritt]:
    if not schluessel:
        return []
    return list(db.execute(select(Schritt).where(Schritt.schluessel.in_(schluessel))).scalars())


def _lauf_posten(db: Session, anfrage: dict) -> list[int]:
    """Posten-Nummern der frueheren, schon gebuchten Scans desselben Laufs."""
    ids = list(anfrage.get("lauf_posten") or [])
    for s in _schritt_ergebnisse(db, list(anfrage.get("lauf_schritte") or [])):
        p = (s.antwort or {}).get("posten") if s.status == "erledigt" else None
        if p and p.get("id") is not None and p["id"] not in ids:
            ids.append(p["id"])
    return ids


async def _ausfuehren(db: Session, art: str, anfrage: dict, vor_commit) -> dict | None:
    """Fuehrt den Schritt wie der Lauf aus. DomainError geht nach oben, nichts ist gebucht."""
    if art == "einbuchen":
        roh = {k: v for k, v in anfrage.items() if k != "lauf_schritte"}
        roh["lauf_posten"] = _lauf_posten(db, anfrage)
        aus = await einbuchen_ausfuehren(EinbuchenIn.model_validate(roh), db, vor_commit)
        return aus.model_dump(mode="json")
    if art == "lagern":
        return lagern_ausfuehren(LagernIn.model_validate(anfrage), db, vor_commit).model_dump(mode="json")
    return schritt_aktionen.ausfuehren(db, art, anfrage, vor_commit)


def _ohne_foto(anfrage: dict) -> dict:
    """Das Foto (base64) bleibt nur so lange in der Zeile, wie der Schritt
    darauf wartet, ausgefuehrt zu werden; danach liegt es als Datei im Volume."""
    if "jpeg" not in anfrage:
        return anfrage
    return {**{k: v for k, v in anfrage.items() if k != "jpeg"}, "jpeg_kb": len(anfrage["jpeg"]) * 3 // 4 // 1024}


def _abschliessen(db: Session, s: Schritt, antwort: dict) -> None:
    """Status, Antwort und Anfrage (ohne Foto) nach einer Ausfuehrung, im selben Commit."""
    if s not in db:
        db.add(s)  # Konflikt und Rueckfragen buchen nichts, also auch ohne vor_commit
    s.status, s.meldung = _status_aus(s.art, antwort)
    s.antwort_json, s.geaendert_am = json.dumps(antwort), _jetzt()
    s.anfrage_json = json.dumps(_ohne_foto(s.anfrage))
    db.commit()


def _abschluss_bereit(db: Session, anfrage: dict) -> tuple[bool, AbschlussIn | None]:
    """Bereit, wenn kein Scan des Laufs mehr offen ist. Ein nie angekommener
    Schluessel gilt als verworfen: die App sendet in Reihenfolge, was fehlt, hat
    sie vor dem Senden selbst gestrichen."""
    refs = _schritt_ergebnisse(db, list(anfrage.get("schritte") or []))
    if any(r.status in ("klaeren", "laeuft") for r in refs):
        return False, None
    posten, sachen = [], []
    for r in refs:
        a = r.antwort or {}
        if r.status != "erledigt" or a.get("art") not in ("neu", "mehr"):
            continue
        if a.get("posten") and a["posten"]["id"] not in posten:
            posten.append(a["posten"]["id"])
        if a.get("sache") and a["sache"]["id"] not in sachen:
            sachen.append(a["sache"]["id"])
    if not posten and not sachen:
        return True, None
    roh = {k: v for k, v in anfrage.items() if k != "schritte"}
    return True, AbschlussIn.model_validate({**roh, "posten": posten, "sachen": sachen})


def _abschluss(db: Session, s: Schritt, vor_commit) -> None:
    bereit, body = _abschluss_bereit(db, s.anfrage)
    if not bereit:
        s.status, s.geaendert_am = "wartet", _jetzt()
        vor_commit()
        db.commit()
        return
    if body is None:  # nichts gebucht, also kein Einkauf
        s.status, s.antwort_json, s.geaendert_am = "erledigt", None, _jetzt()
        vor_commit()
        db.commit()
        return
    aus = abschluss_ausfuehren(body, db, vor_commit)
    s.status, s.geaendert_am = "erledigt", _jetzt()
    s.antwort_json = json.dumps(aus.model_dump(mode="json")) if aus else None
    db.commit()


def _wartende_abschluesse(db: Session) -> None:
    """Nach jeder Entscheidung: was auf einen anderen Schritt wartet, nachholen
    (Abschluesse, deren Lauf fertig ist; Aktionen an einem Stueck aus dem Keller).
    Eine Runde je Kette: was ein Nachgeholter freigibt, kommt beim naechsten Mal."""
    for s in db.execute(select(Schritt).where(Schritt.status == "wartet")
                        .order_by(Schritt.gescannt_am, Schritt.id)).scalars().all():
        schluessel = s.schluessel
        try:
            if s.art == "abschluss":
                _abschluss(db, s, lambda: None)
                continue
            antwort = _aktion_nachholen(db, s)
        except schritt_aktionen.Warten:
            db.rollback()
            continue
        except (DomainError, ValidationError) as fehler:
            db.rollback()
            if isinstance(fehler, DomainError) and _voruebergehend(fehler):
                continue  # bleibt wartend, das naechste Senden stoesst es wieder an
            s = _per_schluessel(db, schluessel)
            s.status, s.geaendert_am = "fehler", _jetzt()
            s.meldung = (fehler.message if isinstance(fehler, DomainError)
                         else f"Ungültig: {fehler.errors()[0]['msg']}")[:300]
            s.anfrage_json = json.dumps(_ohne_foto(s.anfrage))
            db.commit()
            continue
        _abschliessen(db, s, antwort)


def _aktion_nachholen(db: Session, s: Schritt) -> dict:
    """Eine wartende Aktion ausfuehren (synchron: nur Aktionen warten, kein Einbuchen)."""
    return schritt_aktionen.ausfuehren(db, s.art, s.anfrage, lambda: None)


def _fehler_speichern(db: Session, schluessel: str, art: str, anfrage: dict,
                      gescannt_am: datetime | None, meldung: str) -> Schritt:
    s = _per_schluessel(db, schluessel)
    if s is None:
        s = Schritt(schluessel=schluessel, art=art, anfrage_json=json.dumps(anfrage),
                    gescannt_am=gescannt_am)
        db.add(s)
    s.status, s.meldung, s.geaendert_am = "fehler", meldung[:300], _jetzt()
    db.commit()
    return s


def _alt_laeuft(s: Schritt) -> bool:
    geaendert = s.geaendert_am if s.geaendert_am.tzinfo else s.geaendert_am.replace(tzinfo=timezone.utc)
    return s.status == "laeuft" and _jetzt() - geaendert > _LAEUFT_HOECHSTENS


def _als_unklar(db: Session, s: Schritt) -> None:
    s.status, s.geaendert_am = "fehler", _jetzt()
    s.meldung = ("Der Dienst ist während dieser Buchung ausgefallen. Bitte im Bestand "
                 "nachsehen, ob sie angekommen ist, und dann hier verwerfen.")
    db.commit()


def _bitte_spaeter(fehler: Exception) -> JSONResponse:
    return JSONResponse(status_code=503, content={"error": str(fehler), "details": {"spaeter": True}})


@router.post("/api/schritte", response_model=SchrittOut)
async def schritt_senden(body: SchrittIn, db: Session = Depends(get_db)):
    if body.art not in SCHRITT_ARTEN:
        raise DomainError(f"Unbekannte Art „{body.art}“", {"erlaubt": list(SCHRITT_ARTEN)})
    alt = _per_schluessel(db, body.schluessel)
    if alt is not None:
        if _alt_laeuft(alt):
            _als_unklar(db, alt)
        return _out(alt)

    neu = Schritt(schluessel=body.schluessel, art=body.art, status="laeuft",
                  anfrage_json=json.dumps(body.anfrage), gescannt_am=body.gescannt_am)
    try:
        if body.art == "abschluss":
            _abschluss(db, neu, lambda: db.add(neu))
            if neu.status != "wartet":
                _wartende_abschluesse(db)
            return _out(neu)
        antwort = await _ausfuehren(db, body.art, body.anfrage, lambda: db.add(neu))
    except schritt_aktionen.Warten:
        # Das Stueck dazu entstand im Keller und wartet selbst noch (Rueckfrage).
        db.rollback()
        neu.status, neu.geaendert_am = "wartet", _jetzt()
        db.add(neu)
        db.commit()
        return _out(neu)
    except IntegrityError:
        # Dieselbe Kennung kam zweimal gleichzeitig: die zweite Buchung faellt
        # mit ihrer Transaktion weg, es gilt die erste.
        db.rollback()
        return _out(_per_schluessel(db, body.schluessel))
    except ValidationError as fehler:
        db.rollback()
        return _out(_fehler_speichern(db, body.schluessel, body.art, _ohne_foto(body.anfrage),
                                      body.gescannt_am, f"Ungültige Buchung: {fehler.errors()[0]['msg']}"))
    except DomainError as fehler:
        db.rollback()
        if _voruebergehend(fehler):
            return _bitte_spaeter(fehler)
        return _out(_fehler_speichern(db, body.schluessel, body.art, _ohne_foto(body.anfrage),
                                      body.gescannt_am, fehler.message))
    _abschliessen(db, neu, antwort)
    if neu.status == "erledigt":
        _wartende_abschluesse(db)
    return _out(neu)


@router.get("/api/schritte", response_model=list[SchrittOut])
def schritte(status: list[str] = Query(default=list(OFFEN)), limit: int = 200,
             db: Session = Depends(get_db)):
    """Offene Schritte (Vorgabe: alles ausser erledigt und verworfen), aelteste zuerst."""
    liste = list(db.execute(
        select(Schritt).where(Schritt.status.in_(status))
        .order_by(Schritt.gescannt_am, Schritt.id).limit(min(limit, 500))
    ).scalars())
    for s in liste:
        if _alt_laeuft(s):
            _als_unklar(db, s)
    return [_out(s) for s in liste]


@router.get("/api/schritte/{schluessel}", response_model=SchrittOut)
def schritt(schluessel: str, db: Session = Depends(get_db)):
    s = _per_schluessel(db, schluessel)
    if s is None:
        raise DomainError("Schritt nicht gefunden", {"schluessel": schluessel})
    return _out(s)


def _sperren(db: Session, schluessel: str, erlaubt: tuple[str, ...], neu: str) -> Schritt:
    """Setzt den Status nur, wenn er noch einer der erlaubten ist (ein Doppeltipp
    in App und Web gleichzeitig bucht so nur einmal)."""
    treffer = db.execute(
        update(Schritt)
        .where(Schritt.owner_sub == _owner(db), Schritt.schluessel == schluessel,
               Schritt.status.in_(erlaubt))
        .values(status=neu, geaendert_am=_jetzt())
    ).rowcount
    db.commit()
    s = _per_schluessel(db, schluessel)
    if s is None:
        raise DomainError("Schritt nicht gefunden", {"schluessel": schluessel})
    if not treffer:
        raise DomainError(f"Dieser Schritt ist nicht mehr offen ({s.status}).", {"status": s.status})
    db.refresh(s)
    return s


@router.post("/api/schritte/{schluessel}/antwort", response_model=SchrittOut)
async def schritt_beantworten(schluessel: str, body: SchrittAntwortIn, db: Session = Depends(get_db)):
    s = _sperren(db, schluessel, ("klaeren",), "laeuft")
    unbekannt = set(body.felder) - _ANTWORT_FELDER.get(s.art, set())
    anfrage: dict[str, Any] = {**s.anfrage, **{k: v for k, v in body.felder.items()
                                               if k in _ANTWORT_FELDER.get(s.art, set())}}
    try:
        if unbekannt:
            raise DomainError("Diese Angaben gehören nicht zur Rückfrage", {"felder": sorted(unbekannt)})
        antwort = await _ausfuehren(db, s.art, anfrage, lambda: None)
    except schritt_aktionen.Warten:
        db.rollback()
        s = _per_schluessel(db, schluessel)
        s.anfrage_json, s.status, s.geaendert_am = json.dumps(anfrage), "wartet", _jetzt()
        db.commit()
        return _out(s)
    except (DomainError, ValidationError) as fehler:
        db.rollback()
        s = _per_schluessel(db, schluessel)
        s.status, s.geaendert_am = "klaeren", _jetzt()  # die Frage bleibt offen
        db.commit()
        if isinstance(fehler, DomainError) and _voruebergehend(fehler):
            return _bitte_spaeter(fehler)
        raise fehler if isinstance(fehler, DomainError) else DomainError(
            f"Ungültige Antwort: {fehler.errors()[0]['msg']}", {})
    s.anfrage_json = json.dumps(anfrage)
    _abschliessen(db, s, antwort)
    _wartende_abschluesse(db)
    return _out(s)


@router.post("/api/schritte/{schluessel}/verwerfen", response_model=SchrittOut)
def schritt_verwerfen(schluessel: str, db: Session = Depends(get_db)):
    """Nicht buchen. Fuer Rueckfragen, Fehler und wartende Abschluesse; was schon
    gebucht ist, nimmt der Lauf zurueck, nicht dieser Weg."""
    s = _sperren(db, schluessel, ("klaeren", "fehler", "wartet"), "verworfen")
    _wartende_abschluesse(db)
    return _out(s)


@router.get("/api/offline/strichcodes", response_model=list[StrichcodeOut])
def offline_strichcodes(db: Session = Depends(get_db)):
    """Strichcode -> Werk des Mandanten. Verraet den Besitz: die App legt die
    Liste versiegelt ab (Owner 2026-11-11)."""
    try:
        erkennung.mit_medien_abgleichen(db, _owner(db))
    except DomainError:
        db.rollback()  # medien weg: dann eben der gespeicherte Stand
    zeilen = db.execute(select(Strichcode).where(Strichcode.tt.is_not(None)).order_by(Strichcode.code)).scalars()
    return [StrichcodeOut(code=z.code, tt=z.tt, titel=z.titel, jahr=z.jahr) for z in zeilen]


@router.get("/api/offline/werke")
def offline_werke(request: Request, db: Session = Depends(get_db)):
    """Der oeffentliche Werk-Vault (SMDB) als gzip-TSV, durchgereicht von medien, mit ETag."""
    if not medien.offen(db):
        raise DomainError(medien.warum_zu(db), {})
    try:
        status, inhalt, etag = medien.werke_abzug(request.headers.get("If-None-Match"))
    except DomainError as fehler:
        if _voruebergehend(fehler):
            return _bitte_spaeter(fehler)
        raise
    kopf = {"ETag": etag} if etag else {}
    if status == 304:
        return Response(status_code=304, headers=kopf)
    return Response(content=inhalt, media_type="application/gzip", headers=kopf)


_GEMELDET: dict[str, tuple[float, int, int | None]] = {}


@router.post("/api/postausgang/stand", status_code=204)
def postausgang_stand(body: PostausgangStandIn, db: Session = Depends(get_db)):
    _GEMELDET[_owner(db)] = (time.time(), body.anzahl, body.aeltester_sekunden if body.anzahl else None)
    return Response(status_code=204)


def postausgang_messwerte() -> tuple[int, int | None]:
    """Summe der wartenden Eintraege und Alter des aeltesten, fortgeschrieben bis
    jetzt: wer vor 20 h „4 h alt“ gemeldet hat und seither schweigt, hat 24 h."""
    jetzt = time.time()
    anzahl = sum(a for _, a, _ in _GEMELDET.values())
    alter = [int(al + (jetzt - t)) for t, a, al in _GEMELDET.values() if a and al is not None]
    return anzahl, max(alter) if alter else None
