"""Verkaufsweg ueber Marktdienst (Entscheide 2026-11-08 und 2026-11-09).

Marktdienst ist die Anlaufstelle fuer alle Verkaeufe. Der Knopf „zu Marktdienst"
uebergibt eine Sache (`PUT /api/engine/v1/verkauf/<kennung>`, Token des
Konsumenten `lager`); dort fuehrt der Owner Plattform, Preis, Inserat und
Verkauf. Marktdienst ruft nie zurueck, das Lager holt die Rueckmeldung ab
(`GET /verkauf?geaendert_seit=`), und zwar **nur beim Oeffnen der Seite**
(Owner: kein Hintergrundlauf):

- `offen`/`inseriert`/`reserviert` stehen in `sache.marktdienst`,
- `verkauft` wird der Abgang „verkauft" mit Datum, Erloes und Plattform,
- `zurueckgezogen` leert nur die Markierung.

**„verkaufen" und „verkauft" sind zwei Zustaende** (Owner 2026-11-09):
`sell_decision` ist die Absicht und bleibt beim Uebergeben und beim Verkauf,
wie sie ist; verkauft ist der Abgang. Uebergeben darf nur, wer schon
verkaufen will (`sell_decision` verkaufen oder teiletraeger), und nie, was im
Einsatz ist.

**Filme & Medien gehen ueber medien** (Owner 2026-11-10: Knopf im Lager, der
medien schreibt). Derselbe Knopf setzt dort die Entscheidung „Verkaufen“ bzw.
„Behalten“ (`POST /api/lager/verkaufen`), medien uebergibt an Marktdienst und
bucht den Verkauf; der Abgang kommt ueber `medien.abgaenge_abholen`. An der
Sache steht `medien` (entschieden, Uebergabe laeuft) oder der Stand in
Marktdienst, nachgezogen mit jeder Antwort auf den Abzug (`verkaufsweg_anwenden`).
Der Abgleich hier laesst Filme aus: Marktdienst fuehrt sie unter `ex-<nr>`.

Faellt eine uebergebene Sache aus dem Verkaufsweg (Entscheid zurueck auf
behalten, in Einsatz genommen, Abgang von Hand), zieht der naechste Abgleich
sie in Marktdienst zurueck.

Verkaufen geht auch vor dem Einlagern (Entscheid 2026-11-21): liegt die
Sache noch ohne Grund auf dem Shopfloor, bekommt sie mit dem Verkaufsweg den
Grund „Verkauf vorbereiten“ und wartet nicht mehr aufs Einlagern
(`_grund_folgen`). Faellt sie aus dem Verkaufsweg, geht nur dieser Grund wieder
weg. Einlagern bleibt jederzeit moeglich, der Entscheid bleibt dabei.
`verkaufen` ist der eine Knopf dafuer (Shopfloor, Einbuchen): Film ueber medien,
sonst Entscheid „verkaufen“ und gleich an Marktdienst.

Marktdienst ist einbenutzig wie medien: der Weg ist nur im Mandanten offen,
dem die Verkaufsstelle gehoert (`DEFAULT_OWNER_SUB`).
"""

from __future__ import annotations

import urllib.parse
from datetime import date, datetime, timezone

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.domain import DomainError
from app.logging import get_logger
from app.models import Sache
from app.services.plaetze import protokolliere

logger = get_logger(__name__)

AKTIV = ("offen", "inseriert", "reserviert")
# Film in medien auf „Verkaufen“, in Marktdienst (noch) nicht angekommen.
MEDIEN = "medien"
VERKAUFSWEG = ("verkaufen", "teiletraeger")
GRUND = "verkauf_vorbereiten"
PLATTFORM = {"ebay": "eBay", "kleinanzeigen": "Kleinanzeigen", "vinted": "Vinted",
             "ankauf": "Ankauf", "privat": "Privat"}
GRENZE = 500  # Stuecke je Abruf in Marktdienst

# Bis wohin die Rueckmeldungen abgeholt sind. Prozess-Speicher: nach einem
# Neustart holt der erste Abgleich alles noch einmal, und das aendert nichts,
# weil `_anwenden` nur auf einen Unterschied reagiert.
_seit: str | None = None


def konfiguriert() -> bool:
    return bool(settings.MARKTDIENST_BASE_URL and settings.MARKTDIENST_ENGINE_TOKEN)


def offen(db: Session) -> bool:
    return konfiguriert() and (db.info.get("owner_sub") or settings.DEFAULT_OWNER_SUB) \
        == settings.DEFAULT_OWNER_SUB


def _pruefe_offen(db: Session) -> None:
    if not konfiguriert():
        raise DomainError("Marktdienst ist nicht angebunden (MARKTDIENST_ENGINE_TOKEN fehlt).", {})
    if not offen(db):
        raise DomainError("Der Verkauf über Marktdienst ist nur im Konto des Owners offen.", {})


def warum_nicht(s: Sache) -> str | None:
    """Warum diese Sache nicht an Marktdienst gehen kann, oder None."""
    from app.services.electronics import _ist_exemplar

    if s.abgang is not None:
        return "schon abgegangen"
    if _ist_exemplar(s):
        from app.services import medien
        return None if medien.konfiguriert() else "medien ist nicht angebunden"
    if s.in_active_use:
        return "im Einsatz"
    if s.sell_decision not in VERKAUFSWEG:
        return "erst den Entscheid auf „verkaufen“ oder „Teileträger“ setzen"
    return None


def _ruf(methode: str, pfad: str, **kw) -> dict:
    kw.setdefault("timeout", settings.MARKTDIENST_TIMEOUT_SEC)
    try:
        antwort = httpx.request(
            methode, f"{settings.MARKTDIENST_BASE_URL.rstrip('/')}/api/engine/v1{pfad}",
            headers={"Authorization": f"Bearer {settings.MARKTDIENST_ENGINE_TOKEN}"}, **kw,
        )
    except httpx.HTTPError as fehler:
        logger.warning("marktdienst_nicht_erreichbar", pfad=pfad, fehler=type(fehler).__name__)
        raise DomainError("Marktdienst ist gerade nicht erreichbar.", {"spaeter": True}) from fehler
    if antwort.status_code in (401, 403):
        # Ein falscher Schluessel liest sich sonst wie ein toter Dienst.
        raise DomainError(f"Marktdienst lehnt den Schlüssel des Lagers ab ({antwort.status_code}).", {})
    if antwort.status_code >= 400:
        raise DomainError(f"Marktdienst antwortet {antwort.status_code}",
                          {"pfad": pfad, "status": antwort.status_code,
                           "antwort": antwort.text[:200]})
    return antwort.json() if antwort.content else {}


def daten(s: Sache) -> dict:
    """Was an Marktdienst geht. Kein Platz, kein Verbleib, keine Notiz."""
    d: dict = {"bezeichnung": s.name[:300], "zustand": s.condition, "menge": 1}
    for feld, wert, laenge in (("warengruppe", s.category, 40), ("marke", s.brand, 100),
                               ("modell", s.model, 150)):
        if wert:
            d[feld] = wert[:laenge]
    if s.barcode and s.barcode.isdigit() and len(s.barcode) in (8, 12, 13, 14):
        d["gtin"] = s.barcode
    if s.purchase_price is not None:
        d["einkaufspreis"] = round(float(s.purchase_price), 2)
    return d


def _hole(db: Session, asset_id: int) -> Sache:
    s = db.get(Sache, asset_id)
    if s is None:
        raise DomainError("Sache nicht gefunden", {"asset_id": asset_id})
    return s


def uebergeben(db: Session, asset_id: int) -> Sache:
    """Eine Sache an Marktdienst geben (auch erneut, dann nur Angaben nachtragen)."""
    s = _hole(db, asset_id)
    if _film(s):
        return _ueber_medien(db, s, "verkaufen")
    _pruefe_offen(db)
    grund = warum_nicht(s)
    if grund:
        raise DomainError(f"{s.kennung} kann nicht an Marktdienst: {grund}.", {"grund": grund})
    antwort = _ruf("PUT", f"/verkauf/{s.kennung}", json=daten(s))
    _anwenden(db, s, antwort)
    db.flush()
    return s


def verkaufen(db: Session, asset_id: int) -> Sache:
    """Ein Knopf, auch vor dem Einlagern: Film ueber medien, sonst Entscheid
    „verkaufen“ und, wenn Marktdienst angebunden ist, gleich uebergeben."""
    s = _hole(db, asset_id)
    if _film(s):
        return _ueber_medien(db, s, "verkaufen")
    if s.abgang is not None:
        raise DomainError(f"{s.kennung} ist schon abgegangen.", {"grund": "schon abgegangen"})
    if s.in_active_use:
        raise DomainError(f"{s.kennung} ist im Einsatz und bleibt.", {"grund": "im Einsatz"})
    if s.sell_decision not in VERKAUFSWEG:
        protokolliere(db, "sache", s.id, "sell_decision", s.sell_decision, "verkaufen")
        s.sell_decision = "verkaufen"
    if not offen(db):
        db.flush()
        return s
    return uebergeben(db, asset_id)


def _unterwegs(stand: str | None) -> bool:
    return stand in AKTIV or stand == MEDIEN


def _grund_folgen(db: Session, s: Sache, alt: str | None) -> None:
    """Shopfloor-Grund dem Verkaufsweg nachfuehren (nur beim Wechsel `alt` -> jetzt)."""
    from app.bereiche import gruende_fuer

    if s.verbleib != "shopfloor" or s.abgang is not None or GRUND not in gruende_fuer(s.bereich):
        return
    if _unterwegs(s.marktdienst) and not _unterwegs(alt) and s.shopfloor_grund is None:
        neu = GRUND
    elif _unterwegs(alt) and not _unterwegs(s.marktdienst) and s.shopfloor_grund == GRUND:
        neu = None
    else:
        return
    protokolliere(db, "sache", s.id, "shopfloor_grund", s.shopfloor_grund, neu)
    s.shopfloor_grund = neu


def zurueckziehen(db: Session, asset_id: int) -> Sache:
    s = _hole(db, asset_id)
    if _film(s):
        return _ueber_medien(db, s, "behalten")
    _pruefe_offen(db)
    try:
        antwort = _ruf("DELETE", f"/verkauf/{s.kennung}")
    except DomainError as fehler:
        if (fehler.details or {}).get("status") != 404:
            raise
        # Marktdienst kennt die Sache nicht (mehr): nur die Markierung loesen.
        antwort = {"status": "zurueckgezogen"}
    _anwenden(db, s, antwort)
    db.flush()
    return s


def _film(s: Sache) -> bool:
    from app.services.electronics import _ist_exemplar

    return _ist_exemplar(s)


def _ueber_medien(db: Session, s: Sache, wahl: str) -> Sache:
    """Film: die Entscheidung in medien setzen, medien fuehrt den Verkauf."""
    from app.services import medien

    if s.abgang is not None:
        raise DomainError(f"{s.kennung} ist schon abgegangen.", {"grund": "schon abgegangen"})
    if not medien.konfiguriert():
        raise DomainError("medien ist nicht angebunden (MEDIEN_TOKEN fehlt).", {})
    if (db.info.get("owner_sub") or settings.DEFAULT_OWNER_SUB) != settings.DEFAULT_OWNER_SUB:
        raise DomainError("Der Verkauf über medien ist nur im Konto des Owners offen.", {})
    try:
        antwort = medien._ruf("POST", "/api/lager/verkaufen",  # noqa: SLF001
                              params={"kennung": s.kennung, "wahl": wahl})
    except medien.NichtErreichbar as fehler:
        raise DomainError("medien ist gerade nicht erreichbar, bitte später noch einmal.", {}) from fehler
    except DomainError as fehler:
        status = (fehler.details or {}).get("status")
        if status == 404:
            raise DomainError(f"{s.kennung} ist in medien noch nicht angekommen; der Abgleich "
                              "läuft gleich, dann noch einmal versuchen.", {"status": 404}) from fehler
        if status == 409:
            raise DomainError(f"{s.kennung} ist in medien schon abgegangen.", {"status": 409}) from fehler
        raise
    stand = dict(antwort)
    if stand.get("entscheidung") != "Verkaufen":
        neu = None
    else:
        neu = stand.get("marktdienst") if stand.get("marktdienst") in AKTIV else MEDIEN
    if neu != s.marktdienst:
        alt = s.marktdienst
        protokolliere(db, "sache", s.id, "marktdienst", alt, neu)
        s.marktdienst = neu
        _grund_folgen(db, s, alt)
    db.flush()
    return s


def verkaufsweg_anwenden(db: Session, weg: dict) -> int:
    """Stand der Filme aus der Antwort auf den Abzug (`verkaufsweg`, Kennung -> Stand).

    So kommt auch eine Entscheidung an, die in medien selbst getroffen wurde.
    Commit macht der Aufrufer. Zurueck: Zahl der geaenderten Sachen.
    """
    if not isinstance(weg, dict):
        return 0
    n = 0
    for s in db.execute(select(Sache).where(Sache.im_bestand())).scalars().all():
        if not _film(s):
            continue
        stand = weg.get(s.kennung)
        neu = None if stand is None else (stand if stand in AKTIV else MEDIEN)
        if neu != s.marktdienst:
            alt = s.marktdienst
            protokolliere(db, "sache", s.id, "marktdienst", alt, neu)
            s.marktdienst = neu
            _grund_folgen(db, s, alt)
            n += 1
    return n


def nachziehen(db: Session, s: Sache) -> None:
    """Nach einer Aenderung von Hand: faellt die Sache aus dem Verkaufsweg, gleich
    zurueckziehen. Scheitert das, holt es der naechste Abgleich nach; die
    Aenderung selbst ist dann schon gespeichert und bleibt."""
    if s.marktdienst not in AKTIV or _film(s) or warum_nicht(s) is None or not offen(db):
        return
    try:
        zurueckziehen(db, s.id)
        db.commit()
    except DomainError as fehler:
        db.rollback()
        logger.warning("marktdienst_zurueckziehen_gescheitert", kennung=s.kennung,
                       grund=str(fehler))


def _datum(wert) -> date | None:
    try:
        return date.fromisoformat(str(wert)[:10]) if wert else None
    except ValueError:
        return None


def _anwenden(db: Session, s: Sache, stand: dict) -> bool:
    """Einen Stand aus Marktdienst an die Sache schreiben. True, wenn sich etwas aenderte."""
    from app.services.electronics import ElectronicAssetService

    status = stand.get("status")
    alt = s.marktdienst
    if status in AKTIV:
        neu = status
    elif status == "verkauft":
        neu = "verkauft"
    elif status == "zurueckgezogen":
        neu = None
    else:
        logger.warning("marktdienst_status_unbekannt", kennung=s.kennung, status=status)
        return False
    if neu == alt:
        return False
    protokolliere(db, "sache", s.id, "marktdienst", alt, neu)
    s.marktdienst = neu
    _grund_folgen(db, s, alt)
    # Nur beim Wechsel nach „verkauft" buchen: wer den Abgang danach von Hand
    # zuruecknimmt, bekommt ihn vom naechsten Abgleich nicht wieder, und ein
    # Abgang, den das Lager schon kennt, bleibt, wie er ist.
    if neu == "verkauft" and s.abgang is None:
        erloes = stand.get("erloes")
        plattform = stand.get("plattform")
        ElectronicAssetService(db).abgang(
            s.id, "verkauft", am=_datum(stand.get("verkauft_am")),
            erloes=float(erloes) if erloes is not None else None,
            plattform=PLATTFORM.get(plattform or "", plattform))
    return True


def abgleichen(db: Session) -> dict:
    """Rueckmeldungen abholen, danach zurueckziehen, was nicht mehr verkauft werden soll.

    Commit macht der Aufrufer. Laeuft beim Oeffnen der Seite (Web und Lager-App).
    """
    global _seit
    if not offen(db):
        return {"angebunden": False}
    seit = _seit
    geholt = geaendert = 0
    while True:
        pfad = "/verkauf" + (f"?{urllib.parse.urlencode({'geaendert_seit': seit})}" if seit else "")
        antwort = _ruf("GET", pfad)
        stuecke = antwort.get("stuecke") or []
        for stand in stuecke:
            s = db.execute(select(Sache).where(Sache.kennung == stand.get("schluessel"))) \
                .scalar_one_or_none()
            if s is not None:
                geaendert += _anwenden(db, s, stand)
        seit = antwort.get("bis") or seit
        geholt += len(stuecke)
        if len(stuecke) < GRENZE:
            break

    zurueck = 0
    for s in db.execute(select(Sache).where(Sache.marktdienst.in_(AKTIV))).scalars().all():
        if _film(s) or warum_nicht(s) is None:
            continue
        try:
            zurueckziehen(db, s.id)
            zurueck += 1
        except DomainError as fehler:
            # Schon verkauft (409) o. ae.: der naechste Abgleich bringt den Stand.
            logger.warning("marktdienst_zurueckziehen_gescheitert", kennung=s.kennung,
                           grund=str(fehler))
    db.flush()
    _seit = seit
    if geholt or zurueck:
        logger.info("marktdienst_abgeglichen", geholt=geholt, geaendert=geaendert,
                    zurueckgezogen=zurueck)
    return {"angebunden": True, "geholt": geholt, "geaendert": geaendert,
            "zurueckgezogen": zurueck,
            "zeit": datetime.now(timezone.utc).isoformat(timespec="seconds")}
