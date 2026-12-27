"""Einheiten, Mengen und Reihenfolge des Verbrauchs (app/domain.py), ohne Datenbank."""

from datetime import date, datetime
from types import SimpleNamespace

import pytest

from app.domain import (
    DomainError,
    fifo_sort_key,
    normalise_amount,
    normalise_unit,
    validate_unit,
)


def _posten(nr, mhd=None, gekauft=None):
    return SimpleNamespace(id=nr, mhd=mhd, purchase_date=gekauft)


def _reihenfolge(posten):
    return [p.id for p in sorted(posten, key=fifo_sort_key)]


# --- Einheiten ---------------------------------------------------------------

@pytest.mark.parametrize("roh,erwartet", [
    ("g", "g"), (" Gramm ", "g"), ("KG", "g"), ("l", "ml"), ("Liter", "ml"),
    ("ml", "ml"), ("Stück", "piece"), ("stk", "piece"), ("piece", "piece"),
])
def test_bekannte_einheit_wird_basiseinheit(roh, erwartet):
    assert validate_unit(roh) == erwartet


@pytest.mark.parametrize("roh", ["", "  ", "Dose", "EL", "mg", "cl", "g; DROP", "pieces"])
def test_unbekannte_einheit_wird_abgelehnt(roh):
    with pytest.raises(DomainError) as fehler:
        validate_unit(roh)
    assert fehler.value.details["unit"] == roh


def test_normalise_unit_bleibt_nachsichtig_fuer_gespeicherte_werte():
    # Alte Zeilen duerfen eine Einheit tragen, die heute niemand mehr eingeben kann.
    # Wer sie liest, bekommt sie unveraendert zurueck statt eines Fehlers.
    assert normalise_unit("Dose") == "dose"


# --- Mengen ------------------------------------------------------------------

def test_menge_wird_mit_der_einheit_skaliert():
    assert normalise_amount(1.5, "kg") == (1500.0, "g")
    assert normalise_amount(2, "Liter") == (2000.0, "ml")
    assert normalise_amount(3, "stk") == (3, "piece")


@pytest.mark.parametrize("menge", [float("nan"), float("inf"), float("-inf")])
def test_menge_muss_eine_endliche_zahl_sein(menge):
    with pytest.raises(DomainError):
        normalise_amount(menge, "g")


@pytest.mark.parametrize("menge", [None, "3", True])
def test_menge_muss_eine_zahl_sein(menge):
    with pytest.raises(DomainError):
        normalise_amount(menge, "g")


# --- Reihenfolge: zuerst was zuerst ablaeuft, dann was zuerst gekauft wurde ---

def test_frueheres_mhd_zuerst():
    posten = [_posten(1, date(2027, 3, 1)), _posten(2, date(2027, 1, 15)), _posten(3, date(2027, 2, 1))]
    assert _reihenfolge(posten) == [2, 3, 1]


def test_gleiches_mhd_dann_aelterer_einkauf():
    mhd = date(2027, 1, 1)
    posten = [_posten(1, mhd, date(2026, 12, 20)), _posten(2, mhd, date(2026, 11, 2)),
              _posten(3, mhd, None)]
    assert _reihenfolge(posten) == [2, 1, 3]


def test_ohne_mhd_kommt_nach_jedem_mhd_auch_wenn_aelter_gekauft():
    posten = [_posten(1, None, date(2020, 1, 1)), _posten(2, date(2031, 6, 1), date(2026, 12, 1))]
    assert _reihenfolge(posten) == [2, 1]


def test_ohne_mhd_entscheidet_der_einkauf_dann_die_nummer():
    posten = [_posten(5, None, None), _posten(4, None, None), _posten(3, None, date(2026, 5, 1))]
    assert _reihenfolge(posten) == [3, 4, 5]


def test_datum_zeitstempel_und_text_ordnen_nach_dem_tag():
    # Ein MHD als Text oder mit Uhrzeit darf die Reihenfolge nicht kippen:
    # verglichen wird der Tag, nicht die Schreibweise.
    posten = [
        _posten(1, "2027-01-10"),
        _posten(2, datetime(2027, 1, 9, 23, 59)),
        _posten(3, date(2027, 1, 11)),
        _posten(4, datetime(2027, 1, 10, 0, 0), date(2026, 1, 1)),
    ]
    assert _reihenfolge(posten) == [2, 4, 1, 3]


def test_unlesbares_datum_zaehlt_wie_keines():
    posten = [_posten(1, "10.01.2027"), _posten(2, date(2030, 1, 1))]
    assert _reihenfolge(posten) == [2, 1]
