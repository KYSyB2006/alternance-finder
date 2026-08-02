"""Tests du client API, sans réseau.

Une fausse session HTTP remplace `requests.Session`. Cela permet de tester
exactement ce qui compte et qu'on ne peut pas vérifier autrement : le
renouvellement du jeton, la réaction aux quotas, la pagination et l'écriture
au cache — y compris les cas d'erreur, difficiles à provoquer sur la vraie API.
"""

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from collecte.client import (  # noqa: E402
    CacheReponses,
    ClientFranceTravail,
    EchecAuthentification,
    QuotaDepasse,
    Requete,
)


class FausseReponse:
    def __init__(self, status_code=200, charge=None, headers=None):
        self.status_code = status_code
        self._charge = charge if charge is not None else {}
        self.headers = headers or {}

    def json(self):
        return self._charge

    @property
    def text(self):
        return json.dumps(self._charge, ensure_ascii=False)

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class FausseSession:
    """Rejoue une file de réponses programmée et enregistre les appels."""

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


def page(n):
    return {"resultats": [offre(str(i)) for i in range(n)]}


@pytest.fixture
def cache(tmp_path):
    return CacheReponses(tmp_path / "cache")


# ── Requete ──────────────────────────────────────────────────────────────────


def test_parametres_omet_les_champs_vides():
    assert Requete(mots_cles="data").parametres() == {"motsCles": "data"}


def test_parametres_complets():
    params = Requete(
        mots_cles="data",
        code_rome="M1403",
        departement="90",
        type_contrat="CDD",
        publiee_depuis=7,
    ).parametres()
    assert params == {
        "motsCles": "data",
        "codeROME": "M1403",
        "departement": "90",
        "typeContrat": "CDD",
        "publieeDepuis": 7,
    }


def test_cle_stable_et_discriminante():
    a, b = Requete(mots_cles="data"), Requete(mots_cles="data")
    assert a.cle() == b.cle()
    assert a.cle() != Requete(mots_cles="ia").cle()


def test_requete_utilisable_comme_cle_de_dictionnaire():
    """L'agent de veille indexera ses statistiques par requête."""
    stats = {Requete(mots_cles="data"): 3}
    assert stats[Requete(mots_cles="data")] == 3


# ── Jeton ────────────────────────────────────────────────────────────────────


def test_jeton_demande_une_seule_fois_si_valide(cache):
    session = FausseSession(reponses_get=[FausseReponse(200, page(1)), FausseReponse(204)])
    client = ClientFranceTravail("id", "secret", cache=cache, session=session)

    client.collecter(Requete(mots_cles="data"), maximum=150)

    assert len(session.appels_post) == 1


def test_jeton_renouvele_avant_expiration(cache):
    session = FausseSession()
    client = ClientFranceTravail("id", "secret", cache=cache, session=session)
    client._jeton = "vieux"
    # Expire dans 10 s : sous la marge de 60 s, donc doit etre renouvele.
    client._expire_le = datetime.now(timezone.utc) + timedelta(seconds=10)

    assert client._jeton_valide() == "jeton-test"
    assert len(session.appels_post) == 1


def test_jeton_conserve_si_encore_large(cache):
    session = FausseSession()
    client = ClientFranceTravail("id", "secret", cache=cache, session=session)
    client._jeton = "encore-bon"
    client._expire_le = datetime.now(timezone.utc) + timedelta(seconds=600)

    assert client._jeton_valide() == "encore-bon"
    assert session.appels_post == []


def test_jeton_400_leve_echec_authentification_avec_le_corps(cache):
    """Un 400 sur l'endpoint de jeton doit exposer le corps de la reponse.

    `raise_for_status()` seul ne donne que le code HTTP ; le corps est ce qui
    distingue un identifiant errone (`invalid_client`) d'un scope non
    souscrit (`invalid_scope`) — la seule maniere de savoir laquelle des deux
    causes est en jeu sans deviner.
    """
    session = FausseSession(
        reponses_post=[
            FausseReponse(400, {"error": "invalid_scope", "error_description": "scope inconnu"})
        ]
    )
    client = ClientFranceTravail("id", "secret", cache=cache, session=session)

    with pytest.raises(EchecAuthentification, match="invalid_scope"):
        client._jeton_valide()


# ── Quotas et erreurs ────────────────────────────────────────────────────────


def test_reessai_apres_429_puis_succes(cache, monkeypatch):
    monkeypatch.setattr("collecte.client.time.sleep", lambda _: None)
    session = FausseSession(
        reponses_get=[
            FausseReponse(429, headers={"Retry-After": "1"}),
            FausseReponse(200, page(2)),
            FausseReponse(204),
        ]
    )
    client = ClientFranceTravail("id", "secret", cache=cache, session=session)

    resultats = client.collecter(Requete(mots_cles="data"), maximum=150)

    assert len(resultats) == 2
    assert client.appels_consommes == 2  # le 429 compte, c'est voulu


def test_429_persistant_leve_quota_depasse(cache, monkeypatch):
    monkeypatch.setattr("collecte.client.time.sleep", lambda _: None)
    session = FausseSession(reponses_get=[FausseReponse(429) for _ in range(6)])
    client = ClientFranceTravail("id", "secret", cache=cache, session=session)

    with pytest.raises(QuotaDepasse):
        client.collecter(Requete(mots_cles="data"))


def test_reessai_sur_erreur_serveur(cache, monkeypatch):
    monkeypatch.setattr("collecte.client.time.sleep", lambda _: None)
    session = FausseSession(
        reponses_get=[
            FausseReponse(503),
            FausseReponse(200, page(1)),
            FausseReponse(204),
        ]
    )
    client = ClientFranceTravail("id", "secret", cache=cache, session=session)

    assert len(client.collecter(Requete(mots_cles="data"), maximum=150)) == 1


def test_204_signifie_aucun_resultat(cache):
    session = FausseSession(reponses_get=[FausseReponse(204)])
    client = ClientFranceTravail("id", "secret", cache=cache, session=session)

    assert client.collecter(Requete(mots_cles="introuvable")) == []


# ── Pagination ───────────────────────────────────────────────────────────────


def test_pagination_s_arrete_sur_page_incomplete(cache):
    session = FausseSession(
        reponses_get=[FausseReponse(200, page(150)), FausseReponse(200, page(20))]
    )
    client = ClientFranceTravail("id", "secret", cache=cache, session=session)

    resultats = client.collecter(Requete(mots_cles="data"), maximum=400)

    assert len(resultats) == 170
    assert len(session.appels_get) == 2


def test_maximum_respecte(cache):
    session = FausseSession(reponses_get=[FausseReponse(200, page(150))] * 5)
    client = ClientFranceTravail("id", "secret", cache=cache, session=session)

    assert len(client.collecter(Requete(mots_cles="data"), maximum=200)) == 200


def test_intervalle_range_correct(cache):
    session = FausseSession(reponses_get=[FausseReponse(200, page(150)), FausseReponse(204)])
    client = ClientFranceTravail("id", "secret", cache=cache, session=session)

    client.collecter(Requete(mots_cles="data"), maximum=300)

    intervalles = [appel[1]["params"]["range"] for appel in session.appels_get]
    assert intervalles == ["0-149", "150-299"]


# ── Cache ────────────────────────────────────────────────────────────────────


def test_cache_ecrit_chaque_page(cache, tmp_path):
    session = FausseSession(
        reponses_get=[FausseReponse(200, page(150)), FausseReponse(200, page(3))]
    )
    client = ClientFranceTravail("id", "secret", cache=cache, session=session)

    client.collecter(Requete(mots_cles="data"), maximum=400)

    assert len(list((tmp_path / "cache").glob("*.json"))) == 2


def test_cache_conserve_la_requete_et_la_charge(cache, tmp_path):
    session = FausseSession(reponses_get=[FausseReponse(200, page(1)), FausseReponse(204)])
    client = ClientFranceTravail("id", "secret", cache=cache, session=session)

    client.collecter(Requete(mots_cles="data analyst", code_rome="M1403"), maximum=150)

    fichier = next((tmp_path / "cache").glob("*.json"))
    enveloppe = json.loads(fichier.read_text(encoding="utf-8"))
    assert enveloppe["requete"]["mots_cles"] == "data analyst"
    assert enveloppe["requete"]["code_rome"] == "M1403"
    assert len(enveloppe["charge"]["resultats"]) == 1


def test_rejouer_deduplique_par_identifiant(cache):
    requete = Requete(mots_cles="data")
    cache.ecrire(requete, 0, {"resultats": [offre("A"), offre("B")]})
    cache.ecrire(requete, 1, {"resultats": [offre("B"), offre("C")]})

    identifiants = [o["id"] for o in cache.rejouer()]

    assert identifiants == ["A", "B", "C"]


def test_rejouer_ignore_un_fichier_corrompu(cache, tmp_path):
    cache.ecrire(Requete(mots_cles="data"), 0, {"resultats": [offre("A")]})
    (tmp_path / "cache" / "corrompu.json").write_text("{ pas du json", encoding="utf-8")

    assert [o["id"] for o in cache.rejouer()] == ["A"]


def test_rejouer_cache_vide(cache):
    assert list(cache.rejouer()) == []
