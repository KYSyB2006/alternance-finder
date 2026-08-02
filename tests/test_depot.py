"""Tests de la couche de dépôt.

Une connexion simulée enregistre le SQL émis et rejoue des résultats programmés.
On vérifie ainsi le contrat qui compte — présence du ON CONFLICT, nombre de
paramètres, découpage en lots, comptage inséré/ignoré — sans serveur PostgreSQL.

Aucun test d'intégration ici : ils vivent tous dans `test_integration.py`, qui
détient la fixture appliquant les migrations. Voir la note en fin de fichier.
"""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from collecte.depot import COLONNES, DepotOffres, ResultatInsertion  # noqa: E402
from collecte.normalisation import Offre  # noqa: E402


class FauxCurseur:
    def __init__(self, journal, resultats):
        self.journal = journal
        self.resultats = resultats
        self._dernier = []

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def execute(self, sql, params=None):
        self.journal.append((sql, params))
        self._dernier = self.resultats.pop(0) if self.resultats else []

    def fetchall(self):
        return self._dernier

    def fetchone(self):
        return self._dernier[0] if self._dernier else None


class FausseConnexion:
    """Rejoue une file de résultats et conserve le SQL émis."""

    def __init__(self, resultats=None):
        self.journal = []
        self.resultats = list(resultats or [])

    def cursor(self):
        return FauxCurseur(self.journal, self.resultats)


def offres(n, prefixe="P"):
    return [
        Offre(source_id=str(i), intitule=f"{prefixe} {i}", entreprise="Acme", commune="Belfort")
        for i in range(n)
    ]


# ── ResultatInsertion ────────────────────────────────────────────────────────


def test_resultat_calcule_le_taux():
    r = ResultatInsertion(inserees=7, ignorees=3)
    assert r.recues == 10
    assert r.taux_doublons == pytest.approx(0.3)


def test_resultat_lot_vide_ne_divise_pas_par_zero():
    assert ResultatInsertion(0, 0).taux_doublons == 0.0


def test_resultat_lisible():
    assert "30.0%" in str(ResultatInsertion(7, 3))


# ── Insertion ────────────────────────────────────────────────────────────────


def test_lot_vide_n_emet_aucun_sql():
    connexion = FausseConnexion()
    assert DepotOffres(connexion).enregistrer([]) == ResultatInsertion(0, 0)
    assert connexion.journal == []


def test_insertion_utilise_on_conflict_do_nothing():
    """C'est la base qui garantit l'unicité, pas un contrôle applicatif."""
    connexion = FausseConnexion(resultats=[[(1,), (2,)]])
    DepotOffres(connexion).enregistrer(offres(2))

    sql, _ = connexion.journal[0]
    assert "ON CONFLICT (empreinte) DO NOTHING" in sql
    assert "RETURNING id" in sql


def test_nombre_de_parametres_coherent():
    connexion = FausseConnexion(resultats=[[(1,), (2,), (3,)]])
    DepotOffres(connexion).enregistrer(offres(3))

    _, params = connexion.journal[0]
    assert len(params) == 3 * len(COLONNES)


def test_comptage_insere_et_ignore():
    """Deux lignes renvoyées sur cinq envoyées : trois doublons rejetés."""
    connexion = FausseConnexion(resultats=[[(1,), (2,)]])

    resultat = DepotOffres(connexion).enregistrer(offres(5))

    assert resultat.inserees == 2
    assert resultat.ignorees == 3
    assert resultat.taux_doublons == pytest.approx(0.6)


def test_tout_en_doublon():
    connexion = FausseConnexion(resultats=[[]])
    resultat = DepotOffres(connexion).enregistrer(offres(4))
    assert resultat == ResultatInsertion(0, 4)


def test_decoupage_en_lots(monkeypatch):
    """Un gros lot est fractionné, et le comptage reste juste sur l'ensemble."""
    monkeypatch.setattr("collecte.depot.TAILLE_LOT", 2)
    connexion = FausseConnexion(resultats=[[(1,), (2,)], [(3,)], [(4,), (5,)]])

    resultat = DepotOffres(connexion).enregistrer(offres(5))

    assert len(connexion.journal) == 3
    assert resultat.inserees == 5


def test_ordre_des_valeurs_suit_les_colonnes():
    connexion = FausseConnexion(resultats=[[(1,)]])
    offre = Offre(
        source_id="ABC",
        intitule="Data Analyst",
        entreprise="Acme",
        commune="Belfort",
        code_rome="M1403",
        url="https://employeur.example/postuler",
    )

    DepotOffres(connexion).enregistrer([offre])

    _, params = connexion.journal[0]
    assert params[COLONNES.index("source_id")] == "ABC"
    assert params[COLONNES.index("intitule")] == "Data Analyst"
    assert params[COLONNES.index("code_rome")] == "M1403"
    assert params[COLONNES.index("empreinte")] == offre.empreinte
    assert params[COLONNES.index("url")] == "https://employeur.example/postuler"


# ── Journal des essais ───────────────────────────────────────────────────────


def test_journaliser_serialise_la_requete_en_json():
    connexion = FausseConnexion()
    DepotOffres(connexion).journaliser_essai(
        {"mots_cles": "data", "code_rome": "M1403"},
        nb_offres_recues=40,
        nb_offres_neuves=28,
        cout_appels=2,
    )

    sql, params = connexion.journal[0]
    assert "INSERT INTO essai_collecte" in sql
    assert json.loads(params[0]) == {"mots_cles": "data", "code_rome": "M1403"}
    assert params[1:] == (40, 28, None, 2, "france_travail")


def test_journaliser_accepte_une_source_explicite():
    connexion = FausseConnexion()
    DepotOffres(connexion).journaliser_essai(
        {"code_rome": "M1806"}, nb_offres_recues=10, nb_offres_neuves=5, source="adzuna"
    )
    _, params = connexion.journal[0]
    assert params[-1] == "adzuna"


def test_journaliser_accepte_les_accents():
    connexion = FausseConnexion()
    DepotOffres(connexion).journaliser_essai({"mots_cles": "chargé d'études"}, 1, 1)
    _, params = connexion.journal[0]
    assert "chargé d'études" in params[0]


# ── Lecture ──────────────────────────────────────────────────────────────────


def test_compter():
    connexion = FausseConnexion(resultats=[[(42,)]])
    assert DepotOffres(connexion).compter() == 42


def test_compter_base_vide():
    connexion = FausseConnexion(resultats=[[]])
    assert DepotOffres(connexion).compter() == 0


def test_sans_vecteur_assemble_le_texte():
    connexion = FausseConnexion(
        resultats=[
            [
                (1, "Data Analyst", "Description longue"),
                (2, "Data Engineer", None),
            ]
        ]
    )

    resultats = DepotOffres(connexion).sans_vecteur()

    assert resultats[0] == (1, "Data Analyst\nDescription longue")
    assert resultats[1] == (2, "Data Engineer")


def test_sans_vecteur_tronque_les_descriptions():
    connexion = FausseConnexion(resultats=[[(1, "Titre", "x" * 5000)]])
    _, texte = DepotOffres(connexion).sans_vecteur()[0]
    assert len(texte) < 2000


def test_rendement_calcule_par_appel():
    connexion = FausseConnexion(
        resultats=[
            [
                ({"mots_cles": "data"}, "france_travail", 4, 8, 120, 30, 4, "2026-07-20"),
                ({"mots_cles": "ia"}, "france_travail", 2, 4, 4, 0, 0, "2026-07-21"),
            ]
        ]
    )

    stats = DepotOffres(connexion).rendement_par_requete()

    assert stats[0]["rendement"] == pytest.approx(15.0)  # 120 neuves / 8 appels
    assert stats[1]["rendement"] == pytest.approx(1.0)
    assert stats[0]["pertinentes_total"] == 30
    # COUNT distinct du SUM : « 4 essais qualifies » n'est pas « 30 pertinentes ».
    assert stats[0]["essais_qualifies"] == 4
    assert stats[1]["essais_qualifies"] == 0


def test_rendement_distingue_par_source():
    """Deux plateformes interrogees avec les memes mots-cles ne se melangent pas."""
    connexion = FausseConnexion(
        resultats=[
            [
                ({"mots_cles": "data"}, "france_travail", 4, 8, 120, 0, 0, "2026-07-20"),
                ({"mots_cles": "data"}, "labonnealternance", 2, 4, 40, 0, 0, "2026-07-20"),
            ]
        ]
    )

    stats = DepotOffres(connexion).rendement_par_requete()

    assert {s["source"] for s in stats} == {"france_travail", "labonnealternance"}


def test_rendement_tolere_requete_serialisee_en_texte():
    """Selon le pilote, JSONB revient en dict ou en chaîne."""
    connexion = FausseConnexion(
        resultats=[[('{"mots_cles": "data"}', "france_travail", 1, 1, 5, 0, 0, None)]]
    )
    stats = DepotOffres(connexion).rendement_par_requete()
    assert stats[0]["requete"] == {"mots_cles": "data"}


def test_rendement_cout_nul_ne_divise_pas_par_zero():
    connexion = FausseConnexion(
        resultats=[[({"mots_cles": "x"}, "france_travail", 0, 0, 0, 0, 0, None)]]
    )
    assert DepotOffres(connexion).rendement_par_requete()[0]["rendement"] == 0.0


# ── Note sur les tests d'intégration ─────────────────────────────────────────
#
# Ce fichier n'en contient plus. Il en hébergeait un — la contrainte UNIQUE
# rejette les doublons — qui supposait le schéma déjà appliqué sans jamais
# l'appliquer lui-même. Il ne passait donc que si un autre fichier de tests
# avait migré la base avant lui.
#
# La dépendance était invisible en local, où l'on travaille sur une base déjà
# initialisée, mais fatale en intégration continue : `pytest -m integration`
# collecte les fichiers par ordre alphabétique, et `test_depot` précède
# `test_integration`, seul détenteur de la fixture qui applique les migrations.
#
# `test_integration.py::test_contrainte_unique_rejette_les_doublons` couvre
# exactement la même propriété, sur une base remise à neuf à chaque test.
# Un test qui ne passe que dans un certain ordre ne prouve rien de plus qu'un
# test absent — il coûte simplement plus cher à diagnostiquer.


def test_compter_sans_vecteur():
    """Sert a annoncer le travail restant avant une indexation longue."""
    connexion = FausseConnexion(resultats=[[(17,)]])
    assert DepotOffres(connexion).compter_sans_vecteur() == 17
    assert "vecteur IS NULL" in connexion.journal[0][0]


def test_compter_sans_vecteur_tout_indexe():
    connexion = FausseConnexion(resultats=[[]])
    assert DepotOffres(connexion).compter_sans_vecteur() == 0


def test_essais_qualifies_distingue_jamais_qualifie_de_zero_pertinent():
    """La colonne nb_pertinentes est nullable, et cette nuance porte une decision.

    NULL signifie « pas encore qualifie », 0 signifie « qualifie, rien de
    pertinent ». Le SUM(COALESCE(...)) les confondait : l'agent de veille ne
    pouvait alors pas savoir s'il devait recompenser sur la pertinence ou se
    rabattre sur les offres neuves, et choisissait le repli en silence.
    """
    connexion = FausseConnexion(
        resultats=[
            [
                # jamais qualifiee
                ({"mots_cles": "jamais"}, "france_travail", 3, 3, 30, 0, 0, None),
                # qualifiee, rien trouve
                ({"mots_cles": "sterile"}, "france_travail", 3, 3, 30, 0, 3, None),
            ]
        ]
    )

    stats = DepotOffres(connexion).rendement_par_requete()

    assert stats[0]["pertinentes_total"] == stats[1]["pertinentes_total"] == 0
    assert stats[0]["essais_qualifies"] == 0
    assert stats[1]["essais_qualifies"] == 3


def test_le_sql_compte_les_qualifications_sans_les_sommer():
    connexion = FausseConnexion(resultats=[[]])
    DepotOffres(connexion).rendement_par_requete()
    sql, _ = connexion.journal[0]
    assert "COUNT(nb_pertinentes)" in sql
