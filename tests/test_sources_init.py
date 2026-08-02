"""Tests du protocole `Source` et de sa construction depuis l'environnement."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from collecte.sources import depuis_environnement, sources_disponibles  # noqa: E402


class FausseSource:
    def __init__(self, nom, disponible):
        self.nom = nom
        self._disponible = disponible
        self.appels_consommes = 0

    @property
    def disponible(self):
        return self._disponible

    def collecter(self, mots_cles, maximum=100, **options):
        return []


def test_sources_disponibles_ne_garde_que_les_configurees():
    toutes = [FausseSource("a", True), FausseSource("b", False), FausseSource("c", True)]

    resultat = sources_disponibles(toutes)

    assert [s.nom for s in resultat] == ["a", "c"]


def test_sources_disponibles_liste_vide():
    assert sources_disponibles([]) == []


def test_depuis_environnement_sans_aucun_identifiant(monkeypatch):
    for cle in (
        "FT_CLIENT_ID",
        "FT_CLIENT_SECRET",
        "LBA_API_KEY",
        "ADZUNA_APP_ID",
        "ADZUNA_APP_KEY",
    ):
        monkeypatch.delenv(cle, raising=False)

    assert depuis_environnement() == []


def test_depuis_environnement_une_seule_source_configuree(monkeypatch):
    for cle in ("FT_CLIENT_ID", "FT_CLIENT_SECRET", "ADZUNA_APP_ID", "ADZUNA_APP_KEY"):
        monkeypatch.delenv(cle, raising=False)
    monkeypatch.setenv("LBA_API_KEY", "jeton")

    sources = depuis_environnement()

    assert [s.nom for s in sources] == ["labonnealternance"]


def test_depuis_environnement_toutes_configurees(monkeypatch):
    monkeypatch.setenv("FT_CLIENT_ID", "id")
    monkeypatch.setenv("FT_CLIENT_SECRET", "secret")
    monkeypatch.setenv("LBA_API_KEY", "jeton")
    monkeypatch.setenv("ADZUNA_APP_ID", "id")
    monkeypatch.setenv("ADZUNA_APP_KEY", "cle")

    sources = depuis_environnement()

    assert {s.nom for s in sources} == {"france_travail", "labonnealternance", "adzuna"}
