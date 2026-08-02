"""Tests de l'adaptateur France Travail (enveloppe de `ClientFranceTravail`).

Ce module ne réimplémente aucune logique réseau — c'est déjà couvert par
`test_client.py`. Les tests ici portent sur ce que l'enveloppe ajoute :
`disponible` reflète la présence des identifiants sans lever d'exception, et
`collecter` traduit correctement les `**options` génériques du protocole
`Source` vers `Requete`, puis vers des `Offre` normalisées.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from collecte.sources.france_travail import SourceFranceTravail  # noqa: E402


class FausseReponse:
    def __init__(self, status_code=200, charge=None, headers=None):
        self.status_code = status_code
        self._charge = charge if charge is not None else {}
        self.headers = headers or {}

    def json(self):
        return self._charge

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class FausseSession:
    def __init__(self, reponses_get=None, reponses_post=None):
        self.reponses_get = list(reponses_get or [])
        self.reponses_post = list(reponses_post or [])
        self.appels_get = []
        self.appels_post = []

    def post(self, url, **kwargs):
        self.appels_post.append((url, kwargs))
        if self.reponses_post:
            return self.reponses_post.pop(0)
        return FausseReponse(200, {"access_token": "jeton-test", "expires_in": 1500})

    def get(self, url, **kwargs):
        self.appels_get.append((url, kwargs))
        if self.reponses_get:
            return self.reponses_get.pop(0)
        return FausseReponse(204)


def offre(identifiant):
    return {"id": identifiant, "intitule": f"Poste {identifiant}"}


# ── disponibilite ────────────────────────────────────────────────────────────


def test_indisponible_sans_identifiants():
    assert SourceFranceTravail(None, None).disponible is False
    assert SourceFranceTravail("id", None).disponible is False


def test_indisponible_ne_leve_pas_a_la_construction():
    """La regression corrigee : `ClientFranceTravail()` levait avant meme le
    premier appel reseau. L'enveloppe doit rester construisible sans
    identifiants, pour que `sources_disponibles` puisse simplement l'exclure.
    """
    source = SourceFranceTravail(None, None)
    assert source.appels_consommes == 0


def test_collecter_leve_un_message_clair_si_indisponible():
    with pytest.raises(RuntimeError):
        SourceFranceTravail(None, None).collecter("data")


def test_disponible_avec_identifiants(tmp_path):
    from collecte.client import CacheReponses

    source = SourceFranceTravail(
        "id", "secret", cache=CacheReponses(tmp_path / "cache"), session=FausseSession()
    )
    assert source.disponible is True


# ── collecte ─────────────────────────────────────────────────────────────────


def test_collecter_traduit_les_options_en_requete(tmp_path):
    from collecte.client import CacheReponses

    session = FausseSession(
        reponses_get=[FausseReponse(200, {"resultats": [offre("A")]}), FausseReponse(204)]
    )
    source = SourceFranceTravail(
        "id", "secret", cache=CacheReponses(tmp_path / "cache"), session=session
    )

    offres = source.collecter(
        "alternance data", maximum=150, code_rome="M1403", departement="90", publiee_depuis=7
    )

    assert len(offres) == 1
    assert offres[0].source == "france_travail"
    assert offres[0].source_id == "A"

    params = session.appels_get[0][1]["params"]
    assert params["motsCles"] == "alternance data"
    assert params["codeROME"] == "M1403"
    assert params["departement"] == "90"
    assert params["publieeDepuis"] == 7


def test_appels_consommes_reflete_le_client(tmp_path):
    from collecte.client import CacheReponses

    session = FausseSession(reponses_get=[FausseReponse(204)])
    source = SourceFranceTravail(
        "id", "secret", cache=CacheReponses(tmp_path / "cache"), session=session
    )

    source.collecter("data")

    assert source.appels_consommes == 1
