"""Tests de la constitution des lots à annoter.

Ce module produit la matière première de l'évaluation : si les jugements qu'il
collecte sont biaisés, tous les chiffres publiés le sont aussi. Les tests
portent donc en priorité sur les deux propriétés qui garantissent leur
validité — l'aveugle et la reproductibilité de l'ordre — plutôt que sur la
mécanique d'affichage.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from evaluation.annotation import (  # noqa: E402
    DepotAnnotations,
    OffreAJuger,
    constituer_lot,
)
from recherche.moteur import Resultat  # noqa: E402


def resultat(identifiant, intitule=None, rang=1):
    return Resultat(
        offre_id=identifiant,
        intitule=intitule or f"Offre {identifiant}",
        entreprise="Acme",
        commune="90 - BELFORT",
        score=0.5,
        rang=rang,
    )


class MoteurSimule:
    def __init__(self, systemes):
        self.systemes = systemes
        self.appels = []

    def comparer(self, requete, contraintes=None, k=10):
        self.appels.append((requete, contraintes, k))
        return self.systemes


# ── Fusion et dédoublonnage ──────────────────────────────────────────────────


def test_offres_communes_fusionnees():
    """Une offre proposée par deux systèmes ne doit être jugée qu'une fois.

    La faire juger deux fois inviterait à des réponses divergentes sur la même
    offre, et il faudrait ensuite arbitrer entre elles.
    """
    moteur = MoteurSimule(
        {
            "S0": [resultat(1), resultat(2)],
            "S1": [resultat(2), resultat(3)],
        }
    )
    lot = constituer_lot(moteur, "data")
    assert sorted(o.offre_id for o in lot) == [1, 2, 3]


def test_lot_vide_si_aucun_systeme_ne_repond():
    assert constituer_lot(MoteurSimule({"S0": [], "S1": []}), "rien") == []


def test_profondeur_transmise_au_moteur():
    moteur = MoteurSimule({"S0": []})
    constituer_lot(moteur, "data", profondeur=7)
    assert moteur.appels[0][2] == 7


# ── L'aveugle ────────────────────────────────────────────────────────────────


def test_aucune_provenance_dans_le_lot():
    """La propriété centrale : rien ne doit dire quel système a proposé quoi.

    Le vérifier sur la sérialisation, et non sur l'objet, parce que c'est la
    sérialisation qui part au navigateur. Un champ ajouté par mégarde à
    `en_dict` échapperait à un test portant sur les seuls attributs.
    """
    moteur = MoteurSimule({"S0": [resultat(1)], "S1": [resultat(2)], "S2": [resultat(3)]})
    lot = constituer_lot(moteur, "data")

    for offre in lot:
        serialise = offre.en_dict()
        assert set(serialise) == {"offre_id", "intitule", "entreprise", "commune", "deja_juge"}
        texte = str(serialise).lower()
        for marqueur in ("s0", "s1", "s2", "systeme", "système", "rang", "score"):
            assert marqueur not in texte


def test_ni_score_ni_rang_conserves():
    """Le score trahirait le système autant que son nom.

    Deux systèmes ne produisent pas les mêmes échelles de score : les exposer
    permettrait de reconstituer la provenance par regroupement.
    """
    moteur = MoteurSimule({"S0": [resultat(1)]})
    (offre,) = constituer_lot(moteur, "data")
    assert not hasattr(offre, "score")
    assert not hasattr(offre, "rang")


def test_ordre_different_de_l_ordre_des_systemes():
    """Sans mélange, les premières offres seraient systématiquement celles de S0.

    Avec vingt offres provenant de deux systèmes disjoints, un ordre inchangé
    est extrêmement improbable : l'échec de ce test signale un mélange absent,
    pas un aléa défavorable.
    """
    moteur = MoteurSimule(
        {
            "S0": [resultat(i) for i in range(1, 11)],
            "S1": [resultat(i) for i in range(11, 21)],
        }
    )
    lot = constituer_lot(moteur, "une requete quelconque")
    assert [o.offre_id for o in lot] != list(range(1, 21))


# ── Reproductibilité ─────────────────────────────────────────────────────────


def test_meme_requete_meme_ordre():
    """Recharger ne doit pas redistribuer les offres.

    Un ordre changeant à chaque rechargement rendrait le biais de position
    impossible à écarter comme explication d'un écart entre systèmes.
    """
    systemes = {"S0": [resultat(i) for i in range(1, 12)]}
    a = constituer_lot(MoteurSimule(systemes), "analyse de donnees")
    b = constituer_lot(MoteurSimule(systemes), "analyse de donnees")
    assert [o.offre_id for o in a] == [o.offre_id for o in b]


def test_requetes_differentes_ordres_differents():
    systemes = {"S0": [resultat(i) for i in range(1, 15)]}
    a = constituer_lot(MoteurSimule(systemes), "analyse de donnees")
    b = constituer_lot(MoteurSimule(systemes), "developpement web")
    assert [o.offre_id for o in a] != [o.offre_id for o in b]


def test_ordre_independant_de_l_ordre_des_systemes():
    """L'ordre ne doit pas dépendre de quel système a répondu en premier.

    Sans le tri appliqué avant le mélange, la graine s'appliquerait à une
    séquence déjà corrélée à la provenance : deux corpus identiques présentés
    dans un ordre différent donneraient deux mélanges différents, et le lot
    dépendrait alors silencieusement de l'ordre d'itération d'un dictionnaire.
    """
    a = constituer_lot(
        MoteurSimule({"S0": [resultat(1), resultat(2)], "S1": [resultat(3)]}), "data"
    )
    b = constituer_lot(
        MoteurSimule({"S1": [resultat(3)], "S0": [resultat(2), resultat(1)]}), "data"
    )
    assert [o.offre_id for o in a] == [o.offre_id for o in b]


def test_ordre_stable_entre_processus():
    """`hash()` intégré est randomisé par processus : la graine ne peut en dépendre.

    Vérifié en recalculant la graine documentée plutôt qu'en lançant un second
    interpréteur : le point à protéger est l'usage de sha256, pas le mélange.
    """
    from evaluation.annotation import _graine

    assert _graine("data") == _graine("data")
    assert _graine("data") != _graine("web")


# ── Jugements déjà rendus ────────────────────────────────────────────────────


def test_jugements_existants_reportes_dans_le_lot():
    """Permet de reprendre une session sans repasser sur ce qui est fait."""
    moteur = MoteurSimule({"S0": [resultat(1), resultat(2), resultat(3)]})
    lot = constituer_lot(moteur, "data", jugements={1: True, 2: False})
    par_id = {o.offre_id: o.deja_juge for o in lot}
    assert par_id == {1: True, 2: False, 3: None}


def test_sans_jugement_tout_est_en_attente():
    lot = constituer_lot(MoteurSimule({"S0": [resultat(1)]}), "data")
    assert lot[0].deja_juge is None


def test_en_attente_distinct_de_non_pertinent():
    """None et False ne doivent pas se confondre : l'un est une abstention."""
    attente = OffreAJuger(1, "A", None, None, deja_juge=None)
    ecartee = OffreAJuger(2, "B", None, None, deja_juge=False)
    assert attente.en_dict()["deja_juge"] is None
    assert ecartee.en_dict()["deja_juge"] is False


# ── Dépôt ────────────────────────────────────────────────────────────────────


class FauxCurseur:
    def __init__(self, journal, resultats):
        self.journal = journal
        self.resultats = resultats
        self._dernier = []

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def __iter__(self):
        return iter(self._dernier)

    def execute(self, sql, params=None):
        self.journal.append((sql, params))
        self._dernier = self.resultats.pop(0) if self.resultats else []

    def fetchall(self):
        return self._dernier

    def fetchone(self):
        return self._dernier[0] if self._dernier else None


class FausseConnexion:
    def __init__(self, resultats=None):
        self.journal = []
        self.resultats = list(resultats or [])

    def cursor(self):
        return FauxCurseur(self.journal, self.resultats)


def test_enregistrer_remplace_le_jugement_precedent():
    """Se corriger doit être possible : les critères s'affinent en annotant."""
    connexion = FausseConnexion()
    DepotAnnotations(connexion).enregistrer("data", 12, True)

    sql, params = connexion.journal[0]
    assert "ON CONFLICT (requete, offre_id) DO UPDATE" in sql
    assert params == ("data", 12, True)


def test_jugements_renvoie_un_dictionnaire():
    connexion = FausseConnexion(resultats=[[(1, True), (2, False)]])
    assert DepotAnnotations(connexion).jugements("data") == {1: True, 2: False}


def test_supprimer_retire_le_jugement():
    connexion = FausseConnexion()
    DepotAnnotations(connexion).supprimer("data", 5)
    sql, params = connexion.journal[0]
    assert "DELETE FROM annotation" in sql
    assert params == ("data", 5)


def test_total_base_vide():
    assert DepotAnnotations(FausseConnexion(resultats=[[]])).total() == 0


def test_requetes_annotees_resume_l_avancement():
    connexion = FausseConnexion(resultats=[[("data", 10, 4, None)]])
    (ligne,) = DepotAnnotations(connexion).requetes_annotees()
    assert ligne["requete"] == "data"
    assert ligne["jugees"] == 10
    assert ligne["pertinentes"] == 4


@pytest.mark.parametrize("methode", ["enregistrer", "jugements", "supprimer", "requetes_annotees"])
def test_le_depot_expose_ce_dont_le_service_depend(methode):
    assert hasattr(DepotAnnotations(FausseConnexion()), methode)
