"""Die uebrigen Aktionen aus dem Postausgang der App (Teil 3, seit 2026-11-11).

Owner 2026-11-11: im Keller soll alles gehen, nicht nur Einbuchen und Lagern:
Ausbuchen (einzeln und gesammelt), Angaben am Stueck, Abgang und Vermisst, der
Verkaufen-Knopf, Fotos, Produkte samt Mindestbestand, Quittung korrigieren.
`routes_schritte.py` bucht jede davon genau einmal; hier steht, was sie tut.

Form der Anfrage, fuer alle gleich:
- das Ziel als Nummer (`id`) oder, wenn es im Keller erst entstand, als Kennung
  des Schritts, der es gebucht hat (`schritt`). Ist der noch nicht gebucht
  (Rueckfrage offen), wartet diese Aktion ([Warten]).
- `felder`: der Koerper, den die App sonst an die Route geschickt haette.
- `vorher`: was die App von den Feldern sah, die sie aendert, in den Namen der
  Antwort (`discs`, `verbleib`, `quantity` …).

Konflikt (Owner 2026-11-11): steht ein Feld aus `vorher` beim Dienst heute
anders, hat es seit dem Scan jemand anderes geaendert. Dann wird nichts
ausgefuehrt, der Schritt wartet unter „Klaeren“ mit beiden Staenden, und erst
`trotzdem: true` fuehrt ihn aus. Verglichen werden nur diese Felder, nicht
`updated_at`: der Marktdienst-Abgleich und der medien-Spiegel beruehren Stuecke,
ohne dass sich fuer den Owner etwas geaendert haette.

Fotos haben kein `vorher`: das neuere Bild gewinnt, das alte liegt im Verlauf.
"""

from __future__ import annotations

import base64
import binascii
import json
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import begin_immediate
from app.domain import DomainError
from app.models import Schritt
from app.schemas import (
    AbgangIn,
    ConsumeRequest,
    ElectronicAssetUpdate,
    PlatzCreate,
    PlatzUpdate,
    ProductCreate,
    ProductUpdate,
    StockEntryUpdate,
    TitelAendernIn,
)
from app.services.stock import StockService

AKTIONEN = ("ausbuchen", "verbrauchen", "posten", "sache", "abgang", "marktdienst", "titel",
            "foto", "foto_weg", "produkt_neu", "produkt", "produkt_weg", "platz_neu",
            "platz", "platz_weg",
            "inventur",
            "produkt_foto", "produkt_foto_weg",
            "verkaufen",
            "werkstatt", "werkstatt_ding", "werkstatt_weg",
            "lagern_auswahl")

# Woraus ein im Keller entstandenes Ziel seine Nummer bekommt: Antwort-Schluessel
# des gebuchten Schritts (Einbuchen nennt `sache` bzw. `posten`, Produkt anlegen `produkt`).
_ZIEL = {"ausbuchen": "posten", "posten": "posten", "sache": "sache", "abgang": "sache",
         "marktdienst": "sache", "verkaufen": "sache", "titel": "sache", "foto": "sache", "foto_weg": "sache",
         "produkt": "produkt", "produkt_weg": "produkt",
         "produkt_foto": "produkt", "produkt_foto_weg": "produkt",
         # Ein im Keller benanntes Fach (`platz_neu`) nennt sich in der Antwort `platz`.
         "platz": "platz", "platz_weg": "platz",
         # Gezaehlt wird an einem Fach, auch an einem eben im Keller benannten.
         "inventur": "platz",
         "werkstatt_ding": "sache", "werkstatt_weg": "sache"}


class Warten(Exception):
    """Das Ziel entstand in einem Schritt, der noch nicht gebucht ist."""


def _ziel_aus_schritt(db: Session, schluessel: str, was: str) -> int:
    s = db.execute(select(Schritt).where(Schritt.schluessel == schluessel)).scalar_one_or_none()
    if s is None or s.status in ("verworfen", "fehler"):
        raise DomainError("Das Stück dazu wurde nie gebucht (verworfen oder abgelehnt). "
                          "Diese Änderung hat kein Ziel.", {"schritt": schluessel})
    if s.status != "erledigt":
        raise Warten(schluessel)
    antwort = s.antwort or {}
    ziel = antwort.get(was) or ({"id": antwort.get("produkt_id")} if was == "produkt" else None)
    if not ziel or ziel.get("id") is None:
        raise DomainError("Der Schritt dazu hat nichts gebucht, diese Änderung hat kein Ziel.",
                          {"schritt": schluessel})
    return int(ziel["id"])


def ziel(db: Session, art: str, anfrage: dict) -> int:
    if anfrage.get("id") is not None:
        return int(anfrage["id"])
    if anfrage.get("schritt"):
        return _ziel_aus_schritt(db, str(anfrage["schritt"]), _ZIEL[art])
    raise DomainError("Ohne Ziel (weder Nummer noch Schritt).", {})


def _gleich(a: Any, b: Any) -> bool:
    if a in (None, "") and b in (None, ""):
        return True
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool):
        return abs(float(a) - float(b)) < 1e-6
    return a == b


def unterschiede(jetzt: dict, vorher: dict | None) -> dict:
    """Felder aus `vorher`, die beim Dienst heute anders stehen."""
    return {k: {"vorher": v, "jetzt": jetzt.get(k)}
            for k, v in (vorher or {}).items() if not _gleich(jetzt.get(k), v)}


def _json(o: BaseModel | None) -> dict | None:
    return o.model_dump(mode="json") if o is not None else None


def _konflikt(jetzt: dict, unterschied: dict, was: str) -> dict:
    return {"art": "konflikt", "unterschiede": unterschied, was: jetzt,
            "hinweis": "Seit dem Scan beim Dienst geändert. Trotzdem ausführen oder verwerfen."}


def _ausbuchen(db: Session, anfrage: dict, vor_commit: Callable[[], None]) -> dict:
    from app.api.routes_consume import _emit_consume_events
    from app.api.routes_stock import _entry_out

    ids = [int(i) for i in anfrage.get("posten_ids") or []]
    ids += [_ziel_aus_schritt(db, k, "posten") for k in anfrage.get("posten_schritte") or []]
    if not ids:
        raise DomainError("Keine Posten genannt.", {})
    svc = StockService(db)
    grund = anfrage.get("reason") or "verbraucht"
    # Pruefung und Buchung unter derselben Schreibsperre: sonst sieht die
    # Pruefung 100, eine andere Buchung setzt 70, und ausgebucht wird ohne
    # Konflikt der neue Stand.
    with begin_immediate(db):
        anders = {}
        if not anfrage.get("trotzdem"):
            gesehen = {str(k): v for k, v in (anfrage.get("vorher") or {}).items()}
            for i in ids:
                if str(i) not in gesehen:
                    continue
                e = svc.get_entry(i)
                jetzt = e.quantity if e is not None else None
                if not _gleich(jetzt, gesehen[str(i)]):
                    anders[str(i)] = {"vorher": gesehen[str(i)], "jetzt": jetzt,
                                      "name": e.product.name if e is not None and e.product else None}
        if not anders:
            events = svc.ausbuchen_ganz(ids, reason=grund, source=anfrage.get("source") or "app")
            vor_commit()
            produkte = {svc.get_entry(e.stock_entry_id).product_id for e in events}
    if anders:
        return _konflikt({}, anders, "posten")
    _emit_consume_events(db, produkte)
    posten = [_entry_out(svc.get_entry(i)).model_dump(mode="json") for i in ids]
    return {"art": "gebucht", "anzahl": len(events), "posten_liste": posten}


def _verbrauchen(db: Session, anfrage: dict, vor_commit: Callable[[], None]) -> dict:
    """Teilmenge je Produkt (FIFO wie `/api/stock/consume`). Kein Konflikt: die
    Menge kommt vom aeltesten Posten, gleich wer ihn zuletzt angefasst hat."""
    from app.api.routes_consume import _emit_consume_events

    body = ConsumeRequest.model_validate(anfrage.get("felder") or {})
    with begin_immediate(db):
        events = StockService(db).consume(product_id=body.product_id, amount=body.amount, unit=body.unit,
                                          reason=body.reason, source=body.source,
                                          ref_type=body.ref_type, ref_id=body.ref_id)
        vor_commit()
    _emit_consume_events(db, {body.product_id})
    return {"art": "gebucht", "anzahl": len(events)}


def _platz_neu(db: Session, felder: dict, vor_commit: Callable[[], None]) -> dict:
    """Ein vorgedrucktes Fach-Etikett, im Keller benannt (Owner 2026-11-13).

    Gibt es das Fach mit dieser Kennung inzwischen (im Web benannt), gilt es als
    angelegt: das Etikett ist dasselbe, die Scans danach sollen dort landen.
    """
    from app.api.routes_plaetze import _platz_out
    from app.services.plaetze import PlatzService

    body = PlatzCreate.model_validate(felder)
    svc = PlatzService(db)
    platz = svc.per_kennung(body.kennung or "") if body.kennung else None
    if platz is None:
        platz = svc.anlegen(name=body.name, art=body.art, eltern_id=body.eltern_id,
                            inhalt=body.inhalt, bereich=body.bereich, kennung=body.kennung,
                            gilt_angebrochen=body.gilt_angebrochen, streng=body.streng)
    vor_commit()
    db.commit()
    db.refresh(platz)
    return {"art": "gebucht", "platz": _json(_platz_out(platz, svc.belegung()))}


def _inventur(db: Session, platz_id: int, felder: dict, vor_commit: Callable[[], None]) -> dict:
    """Eine Inventur je Fach aus der App (Stufe 8, seit 2026-11-20), seit
    2026-11-21 auch ueber mehrere Faecher (`faecher`, je Fach Nummer oder Schritt).

    Dieselbe Pruefung wie `POST /api/inventur` (`InventurIn`), derselbe Dienst:
    die Abweichungen landen auf der Bestaetigungsliste, gebucht wird nichts.
    Dass es fuer das Fach schon eine offene Inventur gibt, ist eine fachliche
    Ablehnung (`fehler`), kein Grund zum Wiederholen; erst entscheiden, dann neu zaehlen.
    """
    from app.api.routes_inventur import InventurIn
    from app.services.inventur import InventurService

    body = InventurIn.model_validate({**felder, "platz_id": platz_id})
    # Faecher aus dem Keller: die Nummer kommt aus dem Schritt, der sie benannt hat
    # (wartet, solange der nicht gebucht ist).
    for f in body.faecher or []:
        if f.platz_id is None and f.schritt:
            f.platz_id = _ziel_aus_schritt(db, f.schritt, "platz")
    with begin_immediate(db):
        inv = InventurService(db).anlegen(body.platz_id, body.stuecke, [p.model_dump() for p in body.posten],
                                          body.faecher_liste())
        vor_commit()
    abweichungen = json.loads(inv.abweichungen_json)
    return {"art": "gebucht", "inventur": {
        "id": inv.id, "zustand": inv.zustand,
        "abweichungen": len(abweichungen),
        "offen": sum(1 for a in abweichungen if a["status"] == "offen"),
    }}


def _lagern_auswahl(db: Session, felder: dict, vor_commit: Callable[[], None]) -> dict:
    """Shopfloor-Auswahl in ein Fach aus der App (seit 2026-12-06), wie
    `POST /api/laeufe/lagern/auswahl`, alles oder nichts. Ein im Keller eben
    benanntes Fach kommt als dessen Schritt (`platz_schritt`).
    Die Zeilen tragen den Stand davor (`vorher_*`): Zuruecknehmen geht online
    ueber `/api/laeufe/lagern/zuruecknehmen` wie im Lagern-Lauf.
    """
    from app.api import routes_laeufe as lf
    from app.schemas import AuswahlEinlagernIn

    roh = dict(felder)
    platz_schritt = roh.pop("platz_schritt", None)
    if platz_schritt and roh.get("platz_id") is None:
        roh["platz_id"] = _ziel_aus_schritt(db, str(platz_schritt), "platz")
    body = AuswahlEinlagernIn.model_validate(roh)
    vor_commit()
    aus = lf.lagern_auswahl(body, db)
    return {"art": "gebucht", "platz": _json(aus.platz), "zeilen": [_json(z) for z in aus.gebucht]}


def _werkstatt(db: Session, felder: dict, vor_commit: Callable[[], None]) -> dict:
    """Werkstatt-Dinge einbuchen aus der App (Stufe 6, seit 2026-11-23), wie
    `POST /api/werkstatt`. Das Fach kommt als Nummer, als gescanntes Etikett oder,
    wenn es im Keller erst benannt wurde, als dessen Schritt (`platz_schritt`,
    wartet, solange der nicht gebucht ist).
    Ein Name, der im Fach schon liegt, ist kein Fehler: er steht in `schon_da`.
    """
    from app.api.routes_werkstatt import WerkstattEinbuchenIn, WerkstattEinbuchenOut, _ding
    from app.services import werkstatt
    from app.services.plaetze import pfad

    roh = dict(felder)
    platz_schritt = roh.pop("platz_schritt", None)
    body = WerkstattEinbuchenIn.model_validate(roh)
    platz_id = body.platz_id
    if platz_schritt and platz_id is None and not body.platz_kennung:
        platz_id = _ziel_aus_schritt(db, str(platz_schritt), "platz")
    platz = werkstatt.platz_waehlen(db, platz_id, body.platz_kennung)
    neu, schon_da = werkstatt.anlegen(db, body.namen, platz)
    vor_commit()
    db.commit()
    aus = WerkstattEinbuchenOut(neu=[_ding(x) for x in neu], schon_da=schon_da, pfad=pfad(platz))
    return {"art": "gebucht", "werkstatt": _json(aus)}


def _werkstatt_ding(db: Session, art: str, nummer: int, felder: dict, vorher: dict | None,
                    trotzdem: bool, vor_commit: Callable[[], None]) -> dict:
    """Ein Werkstatt-Ding umbenennen, umziehen (`PUT /api/werkstatt/{id}`) oder in
    den Papierkorb legen. Verglichen wird `vorher` gegen `name` und `platz_id`."""
    from app.api.routes_werkstatt import WerkstattAendernIn, _ding
    from app.services import werkstatt
    from app.services.electronics import ElectronicAssetService

    jetzt = _json(_ding(werkstatt.holen(db, nummer))) or {}
    anders = {} if trotzdem else unterschiede(jetzt, vorher)
    if anders:
        return _konflikt(jetzt, anders, "ding")
    if art == "werkstatt_weg":
        ElectronicAssetService(db).delete(nummer)
        vor_commit()
        db.commit()
        return {"art": "gebucht", "ding": jetzt}
    body = WerkstattAendernIn.model_validate(felder)
    s = werkstatt.aendern(db, nummer, {k: getattr(body, k) for k in body.model_fields_set})
    vor_commit()
    db.commit()
    return {"art": "gebucht", "ding": _json(_ding(s))}


def _platz(db: Session, art: str, nummer: int, felder: dict, vorher: dict | None, trotzdem: bool,
           vor_commit: Callable[[], None]) -> dict:
    """Platz aendern (`PUT /api/plaetze/{id}`) oder loeschen, aus der App (seit 2026-11-14).

    Nur die gesendeten Felder wirken (`model_fields_set`, wie die Route): `eltern_id`
    heisst umziehen, `bereich: null` loest die Kiste vom Bereich. Loeschen geht nur,
    wenn der Platz leer ist; sonst lehnt der Dienst ab und nichts ist gebucht.
    """
    from app.api.routes_plaetze import _platz_out
    from app.services.plaetze import PlatzService

    svc = PlatzService(db)
    platz = svc.get(nummer)
    jetzt = _json(_platz_out(platz, svc.belegung())) or {}
    anders = {} if trotzdem else unterschiede(jetzt, vorher)
    if anders:
        return _konflikt(jetzt, anders, "platz")
    if art == "platz_weg":
        svc.loeschen(nummer)
        vor_commit()
        db.commit()
        return {"art": "gebucht", "platz": {"id": nummer, "kennung": jetzt.get("kennung")}}
    body = PlatzUpdate.model_validate(felder)
    platz = svc.aendern(nummer, {k: getattr(body, k) for k in body.model_fields_set})
    vor_commit()
    db.commit()
    db.refresh(platz)
    return {"art": "gebucht", "platz": _json(_platz_out(platz, svc.belegung()))}


def ausfuehren(db: Session, art: str, anfrage: dict, vor_commit: Callable[[], None]) -> dict:
    """Fuehrt eine Aktion aus oder meldet einen Konflikt (dann ist nichts gebucht).

    Die Routen committen selbst. `vor_commit` haengt den Schritt deshalb VOR
    dem Aufruf an die Sitzung: er geht mit dem ersten Commit der Route hinaus,
    in derselben Transaktion wie die Aenderung.
    """
    from app.api import routes_electronics as el
    from app.api import routes_laeufe as lf
    from app.api import routes_products as pr
    from app.api import routes_stock as st

    if art == "ausbuchen":
        return _ausbuchen(db, anfrage, vor_commit)
    if art == "verbrauchen":
        return _verbrauchen(db, anfrage, vor_commit)
    felder = anfrage.get("felder") or {}
    if art == "produkt_neu":
        body = ProductCreate.model_validate(felder)
        vor_commit()
        return {"art": "gebucht", "produkt": _json(pr.create_product(body, db))}
    if art == "platz_neu":
        return _platz_neu(db, felder, vor_commit)
    if art == "werkstatt":
        return _werkstatt(db, felder, vor_commit)
    if art == "lagern_auswahl":
        return _lagern_auswahl(db, felder, vor_commit)

    nummer = ziel(db, art, anfrage)
    trotzdem = bool(anfrage.get("trotzdem"))
    vorher = anfrage.get("vorher")

    if art in ("platz", "platz_weg"):
        return _platz(db, art, nummer, felder, vorher, trotzdem, vor_commit)
    if art == "inventur":
        return _inventur(db, nummer, felder, vor_commit)
    if art in ("werkstatt_ding", "werkstatt_weg"):
        return _werkstatt_ding(db, art, nummer, felder, vorher, trotzdem, vor_commit)

    if art in ("posten",):
        e = StockService(db).get_entry(nummer)
        if e is None:
            raise DomainError("Posten nicht gefunden", {"posten_id": nummer})
        jetzt = st._entry_out(e).model_dump(mode="json")
        anders = {} if trotzdem else unterschiede(jetzt, vorher)
        if anders:
            return _konflikt(jetzt, anders, "posten")
        body = StockEntryUpdate.model_validate(felder)
        vor_commit()
        return {"art": "gebucht", "posten": _json(st.update_stock(nummer, body, db))}

    if art in ("produkt_foto", "produkt_foto_weg"):
        # Wie Fotos an Sachen ohne `vorher`: das neuere Bild gewinnt.
        if art == "produkt_foto_weg":
            return {"art": "gebucht", "produkt": _json(pr.foto_weg(db, nummer, vor_commit))}
        try:
            roh = base64.b64decode(str(anfrage.get("jpeg") or ""), validate=True)
        except (binascii.Error, ValueError) as fehler:
            raise DomainError("Das Foto ist unlesbar angekommen.", {}) from fehler
        return {"art": "gebucht", "produkt": _json(pr.foto_speichern(db, nummer, roh, vor_commit))}

    if art in ("produkt", "produkt_weg"):
        p = pr.ProductService(db).get(nummer)
        if p is None:
            raise DomainError("Produkt nicht gefunden", {"product_id": nummer})
        jetzt = pr._product_out(p).model_dump(mode="json")
        anders = {} if trotzdem else unterschiede(jetzt, vorher)
        if anders:
            return _konflikt(jetzt, anders, "produkt")
        vor_commit()
        if art == "produkt_weg":
            pr.delete_product(nummer, db)
            return {"art": "gebucht", "produkt": {"id": nummer}}
        return {"art": "gebucht", "produkt": _json(pr.update_product(nummer, ProductUpdate.model_validate(felder), db))}

    # Alles Uebrige gilt einem Stueck (Sache).
    sache = lf._sache(db, nummer)
    jetzt = el._asset_out(sache).model_dump(mode="json")
    anders = {} if trotzdem or art in ("foto", "foto_weg") else unterschiede(jetzt, vorher)
    if anders:
        return _konflikt(jetzt, anders, "sache")
    if art == "sache":
        body = ElectronicAssetUpdate.model_validate(felder)
        vor_commit()
        return {"art": "gebucht", "sache": _json(el.update_asset(nummer, body, db))}
    if art == "abgang":
        body = AbgangIn.model_validate(felder)
        vor_commit()
        return {"art": "gebucht", "sache": _json(el.abgang_buchen(nummer, body, db))}
    if art == "marktdienst":
        vor_commit()
        aus = el.marktdienst_uebergeben(nummer, db) if felder.get("uebergeben", True) \
            else el.marktdienst_zurueckziehen(nummer, db)
        return {"art": "gebucht", "sache": _json(aus)}
    if art == "verkaufen":
        # Wie der Knopf im Web-Shopfloor: Film ueber medien, sonst Entscheid
        # „verkaufen“ und, wenn angebunden, gleich an Marktdienst.
        vor_commit()
        return {"art": "gebucht", "sache": _json(el.verkaufen(nummer, db))}
    if art == "titel":
        body = TitelAendernIn.model_validate(felder)
        vor_commit()
        return {"art": "gebucht", "sache": _json(el.titel_aendern(nummer, body, db))}
    if art == "foto":
        try:
            roh = base64.b64decode(str(anfrage.get("jpeg") or ""), validate=True)
        except (binascii.Error, ValueError) as fehler:
            raise DomainError("Das Foto ist unlesbar angekommen.", {}) from fehler
        aus = lf.foto_speichern(db, nummer, str(felder.get("platz") or "vorne"), roh, vor_commit)
        return {"art": "gebucht", "sache": _json(aus)}
    if art == "foto_weg":
        vor_commit()
        lf.foto_entfernen(nummer, str(felder.get("platz") or "vorne"), db)
        db.commit()  # hatte der Platz kein Bild, committet die Route nicht
        db.refresh(sache)
        return {"art": "gebucht", "sache": _json(el._asset_out(sache))}
    raise AssertionError(art)
