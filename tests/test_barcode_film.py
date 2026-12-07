"""Filmtitel aus einer fremden EAN-Datenbank bereinigen (seit 2026-11-07)."""
from app.services.barcode import filmtitel_bereinigen


def test_zusaetze_fallen_weg():
    assert filmtitel_bereinigen("Inception (DVD, 2010) [Widescreen]") == "Inception"
    assert filmtitel_bereinigen("Der Pate - Blu-ray") == "Der Pate"
    assert filmtitel_bereinigen("Amelie [Blu-ray] [2001]") == "Amelie"
    assert filmtitel_bereinigen("Matrix 4K UHD") == "Matrix"
    assert filmtitel_bereinigen("Herr der Ringe: Die Gefährten (Special Edition)") == "Herr der Ringe: Die Gefährten"


def test_klammer_ohne_zusatz_bleibt():
    assert filmtitel_bereinigen("Up (Pixar)") == "Up (Pixar)"


def test_haendlertitel_ab_dem_traegerwort():
    assert filmtitel_bereinigen("Last Samurai Dvd Fsk 16 Mint") == "Last Samurai"
    assert filmtitel_bereinigen("Avatar 2 Disc Edition DVD neu") == "Avatar"
    assert filmtitel_bereinigen("Dune - Teil 1 4K UHD Steelbook OVP") == "Dune - Teil 1"
    assert filmtitel_bereinigen("Der Pate OVP") == "Der Pate"


def test_titelwoerter_bleiben():
    assert filmtitel_bereinigen("Top Gun") == "Top Gun"
    assert filmtitel_bereinigen("Gut gegen Nordwind") == "Gut gegen Nordwind"
    assert filmtitel_bereinigen("4 Blocks Staffel 1") == "4 Blocks Staffel 1"
