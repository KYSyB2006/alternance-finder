"""Tests de l'adaptateur Adzuna, sans réseau.

Même stratégie que `test_client.py`. Les assertions portent sur la pagination
par numéro de page dans l'URL (pas de paramètre `range` comme France Travail),
l'authentification par `app_id`/`app_key` en paramètres de requête, la
conversion `departement` → `where` via `collecte.departements` (voir la note
en tête du module), et la correspondance des champs de réponse tirée de
l'exemple documenté.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from collecte.sources.adzuna import SourceAdzuna, depuis_reponse_adzuna  # noqa: E402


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
    def __init__(self, reponses_get=None):
        self.reponses_get = list(reponses_get or [])
        self.appels_get = []

    def get(self, url, **kwargs):
        self.appels_get.append((url, kwargs))
        if self.reponses_get:
            return self.reponses_get.pop(0)
        return FausseReponse(200, {"results": []})


def offre_adzuna(identifiant="129698749"):
    return {
        "id": identifiant,
        "title": "Javascript Developer",
        "description": "JavaScript Developer Corporate ...",
        "company": {"display_name": "Corporate Project Solutions"},
        "location": {
            "area": ["UK", "South East England"],
            "display_name": "Marlow, Buckinghamshire",
        },
        "contract_type": "permanent",
        "latitude": 51.571999,
        "longitude": -0.776902,
        "created": "2026-07-01T18:07:39Z",
        "redirect_url": "http://adzuna.co.uk/jobs/land/ad/129698749?v=abc",
    }


def page(resultats):
    return {"results": resultats}


# ── disponibilite ────────────────────────────────────────────────────────────


def test_indisponible_sans_identifiants():
    assert SourceAdzuna(None, None).disponible is False
    assert SourceAdzuna("id", None).disponible is False
    assert SourceAdzuna(None, "cle").disponible is False


def test_disponible_avec_identifiants():
    assert SourceAdzuna("id", "cle").disponible is True


def test_collecter_leve_si_indisponible():
    with pytest.raises(RuntimeError):
        SourceAdzuna(None, None).collecter("peu importe")


# ── parametres de requete ────────────────────────────────────────────────────


def test_mots_cles_devient_what():
    session = FausseSession(reponses_get=[FausseReponse(200, page([]))])
    source = SourceAdzuna("id", "cle", session=session)

    source.collecter("alternance data")

    params = session.appels_get[0][1]["params"]
    assert params["what"] == "alternance data"


def test_departement_converti_en_chef_lieu():
    """Un code de departement est converti en chef-lieu avant d'etre transmis."""
    session = FausseSession(reponses_get=[FausseReponse(200, page([]))])
    source = SourceAdzuna("id", "cle", session=session)

    source.collecter("data", departement="90")

    assert session.appels_get[0][1]["params"]["where"] == "Belfort"


def test_departement_inconnu_ne_transmet_pas_where(caplog):
    session = FausseSession(reponses_get=[FausseReponse(200, page([]))])
    source = SourceAdzuna("id", "cle", session=session)

    source.collecter("data", departement="999")

    assert "where" not in session.appels_get[0][1]["params"]
    assert "999" in caplog.text


def test_where_explicite_transmis():
    session = FausseSession(reponses_get=[FausseReponse(200, page([]))])
    source = SourceAdzuna("id", "cle", session=session)

    source.collecter("data", where="Paris")

    assert session.appels_get[0][1]["params"]["where"] == "Paris"


def test_where_explicite_prime_sur_departement():
    session = FausseSession(reponses_get=[FausseReponse(200, page([]))])
    source = SourceAdzuna("id", "cle", session=session)

    source.collecter("data", where="Paris", departement="90")

    assert session.appels_get[0][1]["params"]["where"] == "Paris"


def test_identifiants_en_parametres_de_requete():
    session = FausseSession(reponses_get=[FausseReponse(200, page([]))])
    source = SourceAdzuna("mon-id", "ma-cle", session=session)

    source.collecter("data")

    params = session.appels_get[0][1]["params"]
    assert params["app_id"] == "mon-id"
    assert params["app_key"] == "ma-cle"


def test_url_contient_le_pays_et_la_page():
    session = FausseSession(reponses_get=[FausseReponse(200, page([]))])
    source = SourceAdzuna("id", "cle", pays="fr", session=session)

    source.collecter("data")

    url = session.appels_get[0][0]
    assert url == "https://api.adzuna.com/v1/api/jobs/fr/search/1"


# ── pagination ───────────────────────────────────────────────────────────────


def test_pagination_s_arrete_sur_page_incomplete():
    session = FausseSession(
        reponses_get=[
            FausseReponse(200, page([offre_adzuna(str(i)) for i in range(50)])),
            FausseReponse(200, page([offre_adzuna("x")])),
        ]
    )
    source = SourceAdzuna("id", "cle", session=session)

    resultats = source.collecter("data", maximum=200)

    assert len(resultats) == 51
    assert len(session.appels_get) == 2


def test_maximum_respecte():
    session = FausseSession(
        reponses_get=[FausseReponse(200, page([offre_adzuna(str(i)) for i in range(50)]))] * 5
    )
    source = SourceAdzuna("id", "cle", session=session)

    assert len(source.collecter("data", maximum=80)) == 80


def test_page_vide_arrete_la_collecte():
    session = FausseSession(reponses_get=[FausseReponse(200, page([]))])
    source = SourceAdzuna("id", "cle", session=session)

    assert source.collecter("introuvable") == []


# ── quotas et erreurs ────────────────────────────────────────────────────────


def test_reessai_apres_429_puis_succes(monkeypatch):
    monkeypatch.setattr("collecte.sources.adzuna.time.sleep", lambda _: None)
    session = FausseSession(
        reponses_get=[
            FausseReponse(429, headers={"Retry-After": "1"}),
            FausseReponse(200, page([offre_adzuna()])),
        ]
    )
    source = SourceAdzuna("id", "cle", session=session)

    resultats = source.collecter("data")

    assert len(resultats) == 1
    assert source.appels_consommes == 2


def test_reessai_sur_erreur_serveur(monkeypatch):
    monkeypatch.setattr("collecte.sources.adzuna.time.sleep", lambda _: None)
    session = FausseSession(reponses_get=[FausseReponse(503), FausseReponse(200, page([]))])
    source = SourceAdzuna("id", "cle", session=session)

    assert source.collecter("data") == []


# ── correspondance des champs ────────────────────────────────────────────────


def test_depuis_reponse_adzuna_champs_de_base():
    o = depuis_reponse_adzuna(offre_adzuna("129698749"))

    assert o.source == "adzuna"
    assert o.source_id == "129698749"
    assert o.intitule == "Javascript Developer"
    assert o.entreprise == "Corporate Project Solutions"
    assert o.type_contrat == "permanent"
    assert o.commune == "Marlow, Buckinghamshire"
    assert o.code_rome is None
    assert o.url == "http://adzuna.co.uk/jobs/land/ad/129698749?v=abc"


def test_depuis_reponse_adzuna_coordonnees():
    o = depuis_reponse_adzuna(offre_adzuna())
    assert o.latitude == pytest.approx(51.571999)
    assert o.longitude == pytest.approx(-0.776902)


def test_depuis_reponse_adzuna_contract_time_en_repli():
    brut = offre_adzuna()
    del brut["contract_type"]
    brut["contract_time"] = "full_time"

    assert depuis_reponse_adzuna(brut).type_contrat == "full_time"


def test_depuis_reponse_adzuna_champs_absents_ne_font_pas_echouer():
    o = depuis_reponse_adzuna({})
    assert o.intitule == "sans intitule"
    assert o.entreprise is None
    assert o.latitude is None
    assert o.longitude is None
    assert o.url is None
