"""Garantie-Alarm (werkzeug/garantie-melden.py), seit 2026-11-14 hier statt in Wall-E."""

import importlib.util
from datetime import date
from pathlib import Path

_PFAD = Path(__file__).resolve().parent.parent / "werkzeug" / "garantie-melden.py"
_spec = importlib.util.spec_from_file_location("garantie_melden", _PFAD)
gm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gm)

HEUTE = date(2026, 11, 14)


def _sache(kennung, ende, abgang=None):
    return {"kennung": kennung, "name": f"Ding {kennung}", "warranty_end": ende, "abgang": abgang}


def test_fenster_grenzen_und_reihenfolge():
    sachen = [
        _sache("S-1", "2026-11-28"),   # genau 14 Tage: drin
        _sache("S-2", "2026-11-29"),   # 15 Tage: draussen
        _sache("S-3", "2026-11-14"),   # heute: drin
        _sache("S-4", "2026-11-13"),   # gestern abgelaufen: draussen
        _sache("S-5", None),           # ohne Garantie
    ]
    treffer = gm.faellige(sachen, HEUTE, 14)
    assert [t["kennung"] for t in treffer] == ["S-3", "S-1"]
    assert [t["tage"] for t in treffer] == [0, 14]


def test_abgegangene_sache_meldet_nichts():
    assert gm.faellige([_sache("S-1", "2026-11-20", abgang="verkauft")], HEUTE, 14) == []


def test_unlesbares_datum_wird_uebersprungen_nicht_geraten():
    assert gm.faellige([_sache("S-1", "bald")], HEUTE, 14) == []


def test_text_nennt_name_kennung_und_tag():
    t = gm.faellige([_sache("S-7", "2026-11-15")], HEUTE, 14)[0]
    assert gm.text(t) == "Garantie von Ding S-7 (S-7) endet morgen, am 2026-11-15."
