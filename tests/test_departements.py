"""Tests de la table departement -> chef-lieu (voir src/collecte/departements.py
pour la provenance : Code officiel geographique de l'INSEE, millesime 2026)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from collecte.departements import CHEFS_LIEUX, chef_lieu  # noqa: E402


def test_101_departements():
    assert len(CHEFS_LIEUX) == 101


def test_metropole_96_departements():
    metropole = {c for c in CHEFS_LIEUX if len(c) == 2}
    assert len(metropole) == 96


def test_outre_mer_5_departements():
    outre_mer = {c for c in CHEFS_LIEUX if len(c) == 3}
    assert outre_mer == {"971", "972", "973", "974", "976"}


def test_corse_2a_2b_plutot_que_20():
    assert "20" not in CHEFS_LIEUX
    assert CHEFS_LIEUX["2A"] == "Ajaccio"
    assert CHEFS_LIEUX["2B"] == "Bastia"


def test_chef_lieu_paris():
    assert chef_lieu("75") == "Paris"


def test_chef_lieu_accepte_minuscule_et_espaces():
    assert chef_lieu(" 2a ") == "Ajaccio"
    assert chef_lieu("2b") == "Bastia"


def test_chef_lieu_code_inconnu_renvoie_none():
    assert chef_lieu("999") is None
    assert chef_lieu("") is None


def test_tous_les_chefs_lieux_sont_non_vides():
    for code, nom in CHEFS_LIEUX.items():
        assert nom, f"chef-lieu vide pour le departement {code}"
