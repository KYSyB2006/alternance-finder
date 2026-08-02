"""Tests de l'adaptateur La Bonne Alternance, sans réseau.

Même stratégie que `test_client.py` : une fausse session HTTP rejoue une file
de réponses programmées. Les assertions portent sur ce qui distingue cet
adaptateur des autres — paramètres de requête propres à l'API (`romes`,
`departements`, `target_diploma_level`), authentification par jeton statique
sans renouvellement, `mots_cles` ignoré — et sur la correspondance des champs
de réponse documentée en tête de `labonnealternance.py`.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from collecte.sources.labonnealternance import (  # noqa: E402
    SourceLaBonneAlternance,
    depuis_reponse_lba,
)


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
        return FausseReponse(200, {"jobs": [], "recruiters": [], "warnings": []})


def offre_lba(identifiant="abc123"):
    return {
        "identifier": {"id": identifiant, "partner_job_id": None, "partner_label": "LBA"},
        "offer": {
            "title": "Développeur web",
            "description": "Conçoit des applications web.",
            "rome_codes": ["M1805", "M1806"],
            "target_diploma": None,
        },
        "contract": {"type": ["Apprentissage"], "start": None, "duration": None, "remote": None},
        "workplace": {
            "siret": "12345678900012",
            "name": "Acme",
            "legal_name": "Acme SAS",
            "location": {
                "address": "1 rue de Paris, 90000 Belfort",
                "geopoint": {"type": "Point", "coordinates": [6.85, 47.64]},
            },
        },
        "publication": {"creation": "2026-07-01T10:00:00Z", "expiration": None},
        "apply": {"url": "https://example.org/postuler", "phone": None, "recipient_id": "rid"},
    }


def charge(jobs=None, warnings=None):
    return {"jobs": jobs or [], "recruiters": [], "warnings": warnings or []}


# ── disponibilite ────────────────────────────────────────────────────────────


def test_indisponible_sans_jeton():
    assert SourceLaBonneAlternance(None).disponible is False
    assert SourceLaBonneAlternance("").disponible is False


def test_disponible_avec_jeton():
    assert SourceLaBonneAlternance("jeton").disponible is True


def test_collecter_leve_si_indisponible():
    with pytest.raises(RuntimeError):
        SourceLaBonneAlternance(None).collecter("peu importe")


# ── parametres de requete ────────────────────────────────────────────────────


def test_mots_cles_ignore_dans_les_parametres():
    """L'API n'a pas de recherche par mots-cles libres, voir l'en-tete du module."""
    session = FausseSession(reponses_get=[FausseReponse(200, charge())])
    source = SourceLaBonneAlternance("jeton", session=session)

    source.collecter("alternance data", code_rome="M1806")

    params = session.appels_get[0][1]["params"]
    assert "what" not in params
    assert "mots_cles" not in params
    assert params["romes"] == "M1806"


def test_departement_devient_departements():
    session = FausseSession(reponses_get=[FausseReponse(200, charge())])
    source = SourceLaBonneAlternance("jeton", session=session)

    source.collecter("", departement="90")

    assert session.appels_get[0][1]["params"]["departements"] == "90"


def test_authentification_par_jeton_bearer():
    session = FausseSession(reponses_get=[FausseReponse(200, charge())])
    source = SourceLaBonneAlternance("mon-jeton", session=session)

    source.collecter("")

    en_tetes = session.appels_get[0][1]["headers"]
    assert en_tetes["Authorization"] == "Bearer mon-jeton"


def test_niveau_diplome_valide_accepte():
    session = FausseSession(reponses_get=[FausseReponse(200, charge())])
    source = SourceLaBonneAlternance("jeton", session=session)

    source.collecter("", target_diploma_level="5")

    assert session.appels_get[0][1]["params"]["target_diploma_level"] == "5"


def test_niveau_diplome_invalide_leve():
    source = SourceLaBonneAlternance("jeton", session=FausseSession())
    with pytest.raises(ValueError):
        source.collecter("", target_diploma_level="9")


def test_champs_absents_ne_produisent_pas_de_parametres():
    session = FausseSession(reponses_get=[FausseReponse(200, charge())])
    source = SourceLaBonneAlternance("jeton", session=session)

    source.collecter("")

    assert session.appels_get[0][1]["params"] == {}


# ── quotas et erreurs ────────────────────────────────────────────────────────


def test_reessai_apres_429_puis_succes(monkeypatch):
    monkeypatch.setattr("collecte.sources.labonnealternance.time.sleep", lambda _: None)
    session = FausseSession(
        reponses_get=[
            FausseReponse(429, headers={"Retry-After": "1"}),
            FausseReponse(200, charge([offre_lba()])),
        ]
    )
    source = SourceLaBonneAlternance("jeton", session=session)

    resultats = source.collecter("")

    assert len(resultats) == 1
    assert source.appels_consommes == 2


def test_reessai_sur_erreur_serveur(monkeypatch):
    monkeypatch.setattr("collecte.sources.labonnealternance.time.sleep", lambda _: None)
    session = FausseSession(reponses_get=[FausseReponse(503), FausseReponse(200, charge())])
    source = SourceLaBonneAlternance("jeton", session=session)

    assert source.collecter("") == []


def test_echec_persistant_renvoie_liste_vide(monkeypatch):
    monkeypatch.setattr("collecte.sources.labonnealternance.time.sleep", lambda _: None)
    session = FausseSession(reponses_get=[FausseReponse(429) for _ in range(6)])
    source = SourceLaBonneAlternance("jeton", session=session)

    assert source.collecter("") == []


# ── correspondance des champs ────────────────────────────────────────────────


def test_depuis_reponse_lba_champs_de_base():
    o = depuis_reponse_lba(offre_lba("abc123"))

    assert o.source == "labonnealternance"
    assert o.source_id == "abc123"
    assert o.intitule == "Développeur web"
    assert o.entreprise == "Acme"
    assert o.code_rome == "M1805,M1806"
    assert o.type_contrat == "Apprentissage"
    assert o.commune == "1 rue de Paris, 90000 Belfort"
    assert o.url == "https://example.org/postuler"


def test_depuis_reponse_lba_geopoint_ordre_lon_lat():
    o = depuis_reponse_lba(offre_lba())
    assert o.longitude == pytest.approx(6.85)
    assert o.latitude == pytest.approx(47.64)


def test_depuis_reponse_lba_date_publication():
    o = depuis_reponse_lba(offre_lba())
    assert o.date_publication is not None
    assert o.date_publication.year == 2026


def test_depuis_reponse_lba_champs_absents_ne_font_pas_echouer():
    o = depuis_reponse_lba({})
    assert o.intitule == "sans intitule"
    assert o.entreprise is None
    assert o.code_rome is None
    assert o.latitude is None
    assert o.longitude is None
    assert o.url is None


def test_collecter_respecte_le_maximum():
    session = FausseSession(
        reponses_get=[FausseReponse(200, charge([offre_lba("a"), offre_lba("b"), offre_lba("c")]))]
    )
    source = SourceLaBonneAlternance("jeton", session=session)

    assert len(source.collecter("", maximum=2)) == 2
