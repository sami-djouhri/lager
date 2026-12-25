"""Inventur je Platz (Stufe 8, 2026-11-14).

Owner-Runde 2026-11-01: „Inventur zaehlt auch Vorrat mit Menge. Eine Abweichung
kommt wie bei Sachen auf die Bestaetigungsliste, nichts wird von selbst gebucht."

Seit 2026-11-21 auch ueber mehrere Faecher in einem Gang (Regal oder Raum,
``faecher`` in ``anlegen``): eine Inventur am Regal, jede Abweichung nennt ihr Fach.

Ablauf: Fach scannen, dann Stuecke scannen (``S-``-Etikett, Seriennummer oder
Strichcode der Sorte) und je Posten die gezaehlte Menge nennen. ``anlegen`` legt
das Gesehene neben das Erwartete und schreibt je Unterschied eine Abweichung:

| art         | was                                                 | Vorschlag beim Uebernehmen            |
|-------------|-----------------------------------------------------|---------------------------------------|
| fehlt       | Sache gehoert hierher, wurde nicht gescannt         | Verbleib ``vermisst`` (Platz bleibt)  |
| gefunden    | Sache galt als vermisst oder verliehen, hier gescannt | Verbleib ``eingelagert``            |
| fremd       | Sache gehoert woandershin oder auf den Shopfloor    | Platz = dieser, ``eingelagert``       |
| menge       | Posten hier, gezaehlte Menge weicht ab              | Menge setzen; weniger = Buchung       |
| unbekannt   | Code passt zu nichts im Bestand                     | kein Vorschlag, nur Hinweis           |

Nichts davon passiert beim Anlegen. Erst ``entscheiden(nr, "uebernehmen")``
aendert eine Zeile; ``verwerfen`` laesst sie, wie sie war. Eine Inventur ist
erledigt, sobald jede Abweichung entschieden ist (``unbekannt`` zaehlt als
entschieden, da gibt es nichts zu tun).

Ein Strichcode nennt die Sorte, nicht das Stueck (lager 0009). Ein gescannter
Strichcode trifft zuerst ein noch nicht gesehenes Stueck dieser Sorte an diesem
Platz, erst dann eines von woanders (``fremd``). Zwei gleiche Discs im Fach
brauchen zwei Scans.

Weniger gezaehlt als gebucht heisst eine Verbrauchsbuchung mit Grund
``inventur`` fuer die Differenz, damit der Verlust nachvollziehbar bleibt und
``eingangsmenge`` stehen bleibt. Mehr gezaehlt setzt nur die Menge hoch, ohne
Ereignis: fuer „es war mehr da" gibt es keinen Grund im Verlustmodell.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.domain import DomainError
from app.models import ConsumptionEvent, Inventur, Product, Sache, StockEntry
from app.services.electronics import ElectronicAssetService
from app.services.plaetze import PlatzService, pfad, protokolliere
from app.services.sachen import ist_strichcode, per_kennung, platzkennung, sachkennung

OFFEN, UEBERNOMMEN, VERWORFEN, HINWEIS = "offen", "uebernommen", "verworfen", "hinweis"
ARTEN_MIT_VORSCHLAG = ("fehlt", "gefunden", "fremd", "menge")


def _jetzt() -> datetime:
    return datetime.now(timezone.utc)


class InventurService:
    def __init__(self, db: Session):
        self.db = db

    # ------------------------------------------------------------ anlegen
    def anlegen(self, platz_id: int, stuecke: list[str], posten: list[dict],
                faecher: list[dict] | None = None) -> Inventur:
        """Eine Zaehlung an einem Platz, auf Wunsch ueber mehrere Faecher darunter.

        ``faecher`` (seit 2026-11-21, Regal oder Raum in einem Gang): je Fach
        ``{"platz_id", "stuecke", "posten"}``. Jedes Fach ist der Platz selbst
        oder liegt darunter. Erwartet wird nur, was in einem gezaehlten Fach
        liegt; ein Fach, das nicht dabei ist, meldet nichts als fehlend.
        Ein Stueck aus Fach A, gesehen in Fach B desselben Gangs, ist genau
        eine Abweichung (``fremd`` nach B), kein zusaetzliches ``fehlt`` in A:
        beides zu uebernehmen saehe sonst nach umgeraeumt UND vermisst aus.
        """
        platz = PlatzService(self.db).get(platz_id)
        if faecher is None:
            faecher = [{"platz_id": platz.id, "stuecke": stuecke, "posten": posten}]
        elif stuecke or posten:
            faecher = [{"platz_id": platz.id, "stuecke": stuecke, "posten": posten}, *faecher]
        if not faecher:
            raise DomainError("Kein Fach gezählt", {})
        darunter = self._unterplaetze(platz.id)
        fach_ids: list[int] = []
        for f in faecher:
            fid = int(f["platz_id"])
            if fid not in darunter:
                raise DomainError("Ein gezähltes Fach liegt nicht unter diesem Platz",
                                  {"platz_id": fid, "unter": platz.kennung})
            if fid in fach_ids:
                raise DomainError("Ein Fach ist doppelt gezählt", {"platz_id": fid})
            fach_ids.append(fid)
        gezaehlt_ids = set(fach_ids)
        for offen in self.db.execute(select(Inventur).where(Inventur.zustand == "offen")).scalars():
            if gezaehlt_ids & self.faecher_von(offen):
                raise DomainError("Für diesen Platz ist noch eine Inventur offen",
                                  {"inventur_id": offen.id})

        faecher_nach_id = {p.id: p for p in PlatzService(self.db).alle() if p.id in gezaehlt_ids}
        erwartet_sachen = self.db.execute(
            select(Sache).where(Sache.platz_id.in_(gezaehlt_ids), Sache.im_bestand())
        ).scalars().all()
        erwartet_posten = self.db.execute(
            select(StockEntry).options(joinedload(StockEntry.product))
            .where(StockEntry.platz_id.in_(gezaehlt_ids), StockEntry.quantity > 0)
        ).scalars().all()
        mehrere = len(fach_ids) > 1

        abweichungen: list[dict] = []
        gesehen_ids: set[int] = set()
        bekannt = {e.id: e for e in erwartet_posten}
        schon_gezaehlt: set[int] = set()

        for f in faecher:
            fach = faecher_nach_id[int(f["platz_id"])]
            ort = {"fach_id": fach.id, "fach": pfad(fach)} if mehrere else {}
            unbekannt: list[str] = []
            for code in f.get("stuecke") or []:
                code = (code or "").strip()
                if not code or platzkennung(code):
                    continue
                s = self._sache_zum_code(code, fach.id, gesehen_ids, gezaehlt_ids)
                if s is None:
                    unbekannt.append(code)
                    continue
                gesehen_ids.add(s.id)
                if s.platz_id == fach.id:
                    if s.verbleib in ("vermisst", "verliehen"):
                        # Verliehen und hier gescannt: es ist zurueck (Stufe 7b).
                        abweichungen.append(self._abw("gefunden", "sache", s.id, s.name,
                                                      soll=s.verbleib, ist="hier", **ort))
                    # eingelagert hier, oder gerade herausgeholt (Shopfloor): nichts zu tun
                else:
                    abweichungen.append(self._abw(
                        "fremd", "sache", s.id, s.name,
                        soll=pfad(s.platz) if s.platz_id else "nicht eingelagert", ist=pfad(fach),
                        vorschlag={"platz_id": fach.id}, **ort,
                    ))
            for p in f.get("posten") or []:
                pid, menge = int(p["id"]), float(p["menge"])
                e = bekannt.get(pid)
                if e is None:
                    raise DomainError("Ein gezählter Posten liegt nicht an diesem Platz", {"id": pid})
                if pid in schon_gezaehlt:
                    raise DomainError("Ein Posten ist doppelt gezählt", {"id": pid})
                schon_gezaehlt.add(pid)
                if menge < 0:
                    raise DomainError("Eine Menge unter null gibt es nicht", {"id": pid})
                if abs(menge - e.quantity) > 1e-6:
                    name = e.product.name if e.product else f"Produkt {e.product_id}"
                    abweichungen.append(self._abw(
                        "menge", "posten", e.id, name, soll=e.quantity, ist=menge,
                        vorschlag={"menge": menge, "unit": e.unit},
                        **({"fach_id": e.platz_id, "fach": pfad(faecher_nach_id[e.platz_id])} if mehrere else {}),
                    ))
            for code in unbekannt:
                # Eine Packung Vorrat, deren Produkt hier keinen Posten hat: beim Namen
                # nennen statt nur die Ziffern (gezaehlt wird Vorrat als Menge am Posten).
                produkt = self.db.execute(
                    select(Product).where(Product.barcode == code)
                ).scalars().first() if ist_strichcode(code) else None
                name = f"{produkt.name} (Vorrat, kein Posten in diesem Fach)" if produkt else code
                abweichungen.append(self._abw("unbekannt", "code", 0, name, soll=None, ist=code,
                                              status=HINWEIS, **ort))
        for s in erwartet_sachen:
            if s.id in gesehen_ids or s.verbleib != "eingelagert":
                # vermisst ist schon gemeldet, Shopfloor liegt bewusst woanders
                continue
            ort = {"fach_id": s.platz_id, "fach": pfad(faecher_nach_id[s.platz_id])} if mehrere else {}
            abweichungen.append(self._abw("fehlt", "sache", s.id, s.name, soll="hier",
                                          ist="nicht gesehen", **ort))
        for nr, a in enumerate(abweichungen, start=1):
            a["nr"] = nr

        inv = Inventur(
            platz_id=platz.id,
            gesehen_json=json.dumps({"stuecke": [c for f in faecher for c in (f.get("stuecke") or [])],
                                     "posten": [p for f in faecher for p in (f.get("posten") or [])],
                                     "faecher": fach_ids,
                                     "erwartet_sachen": len(erwartet_sachen),
                                     "erwartet_posten": len(erwartet_posten)}),
            abweichungen_json=json.dumps(abweichungen),
        )
        self.db.add(inv)
        self.db.flush()
        self._abschliessen_wenn_fertig(inv)
        self.db.flush()
        return inv

    def _unterplaetze(self, wurzel_id: int) -> set[int]:
        """Der Platz selbst und alles darunter (Raum › Regal › Fach › Kiste)."""
        kinder: dict[int | None, list[int]] = {}
        for p in PlatzService(self.db).alle():
            kinder.setdefault(p.eltern_id, []).append(p.id)
        ergebnis, offen = set(), [wurzel_id]
        while offen:
            pid = offen.pop()
            if pid in ergebnis:
                continue
            ergebnis.add(pid)
            offen.extend(kinder.get(pid, []))
        return ergebnis

    @staticmethod
    def faecher_von(inv: Inventur) -> set[int]:
        """Die gezaehlten Faecher; vor 2026-11-21 war es genau der Platz."""
        gesehen = json.loads(inv.gesehen_json or "{}")
        return set(gesehen.get("faecher") or [inv.platz_id])

    def _sache_zum_code(self, code: str, platz_id: int, schon: set[int],
                        gezaehlt: set[int] = frozenset()) -> Sache | None:
        k = sachkennung(code)
        if k:
            s = per_kennung(self.db, k)
            return s if s is not None and s.abgang is None else None
        if ist_strichcode(code):
            kandidaten = self.db.execute(
                select(Sache).where(Sache.barcode == code, Sache.im_bestand())
            ).scalars().all()
            kandidaten = [s for s in kandidaten if s.id not in schon]
            # Erst ein Stueck dieses Fachs, dann eines aus einem anderen gezaehlten
            # Fach desselben Gangs, erst dann eines von woanders.
            kandidaten.sort(key=lambda s: (s.platz_id != platz_id, s.platz_id not in gezaehlt, s.id))
            return kandidaten[0] if kandidaten else None
        return self.db.execute(
            select(Sache).where(Sache.serial == code, Sache.im_bestand())
        ).scalar_one_or_none()

    @staticmethod
    def _abw(art: str, ziel: str, ziel_id: int, name: str, *, soll, ist,
             vorschlag: dict | None = None, status: str = OFFEN,
             fach_id: int | None = None, fach: str | None = None) -> dict:
        a = {"nr": 0, "art": art, "ziel": ziel, "ziel_id": ziel_id, "name": name,
             "soll": soll, "ist": ist, "vorschlag": vorschlag or {}, "status": status}
        if fach_id is not None:
            # Nur bei mehreren Faechern: in welchem Fach die Abweichung steht.
            a["fach_id"], a["fach"] = fach_id, fach
        return a

    # ------------------------------------------------------------ lesen
    def get(self, inventur_id: int) -> Inventur:
        inv = self.db.get(Inventur, inventur_id)
        if inv is None:
            raise DomainError("Inventur nicht gefunden", {"inventur_id": inventur_id})
        return inv

    def liste(self, nur_offen: bool = True) -> list[Inventur]:
        stmt = select(Inventur).order_by(Inventur.begonnen_am.desc(), Inventur.id.desc())
        if nur_offen:
            stmt = stmt.where(Inventur.zustand == "offen")
        return list(self.db.execute(stmt.limit(100)).scalars().all())

    # ------------------------------------------------------------ entscheiden
    def entscheiden(self, inventur_id: int, nr: int, entscheidung: str) -> Inventur:
        if entscheidung not in ("uebernehmen", "verwerfen"):
            raise DomainError("Entscheidung ist uebernehmen oder verwerfen", {"entscheidung": entscheidung})
        inv = self.get(inventur_id)
        if inv.zustand != "offen":
            raise DomainError("Diese Inventur ist schon erledigt", {"inventur_id": inv.id})
        abweichungen = json.loads(inv.abweichungen_json)
        a = next((x for x in abweichungen if x["nr"] == nr), None)
        if a is None:
            raise DomainError("Diese Abweichung gibt es nicht", {"nr": nr})
        if a["status"] != OFFEN:
            raise DomainError("Diese Abweichung ist schon entschieden", {"nr": nr, "status": a["status"]})
        if entscheidung == "uebernehmen":
            self._uebernehmen(inv, a)
            a["status"] = UEBERNOMMEN
        else:
            a["status"] = VERWORFEN
        inv.abweichungen_json = json.dumps(abweichungen)
        self._abschliessen_wenn_fertig(inv)
        self.db.flush()
        return inv

    def verwerfen(self, inventur_id: int) -> Inventur:
        """Die ganze Inventur beiseitelegen: offene Abweichungen gelten als verworfen."""
        inv = self.get(inventur_id)
        abweichungen = json.loads(inv.abweichungen_json)
        for a in abweichungen:
            if a["status"] == OFFEN:
                a["status"] = VERWORFEN
        inv.abweichungen_json = json.dumps(abweichungen)
        inv.zustand, inv.erledigt_am = "verworfen", _jetzt()
        self.db.flush()
        return inv

    def _uebernehmen(self, inv: Inventur, a: dict) -> None:
        if a["art"] in ("fehlt", "gefunden", "fremd"):
            s = self.db.get(Sache, a["ziel_id"])
            if s is None or s.abgang is not None:
                raise DomainError("Die Sache gibt es nicht mehr", {"id": a["ziel_id"]})
            svc = ElectronicAssetService(self.db)
            if a["art"] == "fehlt":
                svc._setze_verbleib(s, "vermisst", None)
            elif a["art"] == "gefunden":
                svc._setze_verbleib(s, "eingelagert", None)
            else:
                # Das Fach, in dem sie gesehen wurde (bei mehreren Faechern nicht der Gang).
                ziel = int(a["vorschlag"].get("platz_id") or inv.platz_id)
                protokolliere(self.db, "sache", s.id, "platz_id", s.platz_id, ziel)
                s.platz_id = ziel
                svc._setze_verbleib(s, "eingelagert", None)
            return
        if a["art"] == "menge":
            e = self.db.get(StockEntry, a["ziel_id"])
            if e is None:
                raise DomainError("Den Posten gibt es nicht mehr", {"id": a["ziel_id"]})
            # Die Abweichung ist "gezaehlt gegen Soll zum Zaehlzeitpunkt". Was seit
            # der Zaehlung verbraucht wurde, bleibt verbraucht: die Differenz wird auf
            # den heutigen Stand angewandt, nicht der Zaehlwert als Absolutwert gesetzt
            # (vorher machte das einen zwischenzeitlichen Verbrauch rueckgaengig).
            gezaehlt = float(a["vorschlag"]["menge"])
            soll_damals = a.get("soll")
            alt = e.quantity
            if soll_damals is None:
                neu = gezaehlt
            else:
                neu = max(0.0, round(alt + (gezaehlt - float(soll_damals)), 4))
            if neu < alt:
                self.db.add(ConsumptionEvent(
                    stock_entry_id=e.id, amount=round(alt - neu, 4), unit=e.unit,
                    reason="inventur", source="inventur", ref_type="inventur", ref_id=inv.id,
                ))
            # Eigenes Feld: "quantity" heisst im Journal Nachbuchung (`services/journal.py`).
            protokolliere(self.db, "posten", e.id, "inventur", alt, neu)
            e.quantity = neu
            return
        raise DomainError("Für diese Abweichung gibt es nichts zu übernehmen", {"art": a["art"]})

    def _abschliessen_wenn_fertig(self, inv: Inventur) -> None:
        abweichungen = json.loads(inv.abweichungen_json)
        if all(a["status"] != OFFEN for a in abweichungen):
            inv.zustand, inv.erledigt_am = "erledigt", _jetzt()
