"""Tests de la comparaison des systèmes.

Ce module produit les chiffres que le projet publiera. Une erreur ici ne se
verrait pas : elle donnerait des résultats plausibles et faux. Les tests
portent donc surtout sur les décisions méthodologiques — quelles requêtes
comptent, comment sont traitées les offres non jugées — plutôt que sur
l'arithmétique, déjà couverte par `test_metriques.py`.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from evaluation.comparaison import (  # noqa: E402
    SEUIL_REFERENCE_INTERPRETABLE,
    avertissements,
    comparer,
    tableau_markdown,
)
from recherche.moteur import Resultat  # noqa: E402


def res(identifiant, rang=1):
    return Resultat(
        offre_id=identifiant,
        intitule=f"Offre {identifiant}",
        entreprise=None,
        commune=None,
        score=0.5,
        rang=rang,
    )


class MoteurSimule:
    """Renvoie un classement fixe par (requête, système)."""

    def __init__(self, classements):
        self.classements = classements
        self.appels = []

    def comparer(self, requete, contraintes=None, k=10):
        self.appels.append((requete, k))
        return {
            systeme: [res(i, r) for r, i in enumerate(ids[:k], 1)]
            for systeme, ids in self.classements[requete].items()
        }


class DepotSimule:
    def __init__(self, jugements):
        self._jugements = jugements

    def jugements(self, requete):
        return dict(self._jugements.get(requete, {}))


# ── Choix des requêtes évaluées ──────────────────────────────────────────────


def test_requete_sans_offre_pertinente_ecartee():
    """La compter à zéro ne mesurerait que l'incomplétude de l'annotation.

    Tous les systèmes en pâtiraient également : l'écart entre eux, seule chose
    qui nous intéresse, n'en serait pas éclairé.
    """
    moteur = MoteurSimule({"vide": {"S0": [1, 2]}, "bonne": {"S0": [1, 2]}})
    depot = DepotSimule({"vide": {1: False, 2: False}, "bonne": {1: True, 2: False}})

    resultat = comparer(moteur, depot, ["vide", "bonne"], k=2)

    assert resultat.requetes_evaluees == ["bonne"]
    assert resultat.requetes_ignorees == ["vide"]


def test_requete_jamais_annotee_ecartee():
    moteur = MoteurSimule({"inconnue": {"S0": [1]}})
    resultat = comparer(moteur, DepotSimule({}), ["inconnue"], k=1)
    assert resultat.requetes_ignorees == ["inconnue"]
    assert resultat.bilans == []


def test_moteur_non_interroge_pour_une_requete_ecartee():
    """Inutile de rejouer une recherche dont le résultat sera jeté."""
    moteur = MoteurSimule({"vide": {"S0": [1]}})
    comparer(moteur, DepotSimule({"vide": {1: False}}), ["vide"], k=1)
    assert moteur.appels == []


# ── Profondeur d'annotation ──────────────────────────────────────────────────


def test_k_superieur_a_la_profondeur_refuse():
    """Au-delà du lot annoté, on mesurerait l'annotation, pas les systèmes.

    Les offres non jugées comptent comme non pertinentes : évaluer plus
    profond que l'annotation pénalise un système pour avoir remonté des offres
    que personne n'a regardées.
    """
    moteur = MoteurSimule({"q": {"S0": [1]}})
    depot = DepotSimule({"q": {1: True}})

    with pytest.raises(ValueError, match="profondeur"):
        comparer(moteur, depot, ["q"], k=20, profondeur_annotation=10)


def test_k_egal_a_la_profondeur_accepte():
    moteur = MoteurSimule({"q": {"S0": [1]}})
    depot = DepotSimule({"q": {1: True}})
    assert comparer(moteur, depot, ["q"], k=10, profondeur_annotation=10).k == 10


def test_k_invalide_refuse():
    moteur = MoteurSimule({"q": {"S0": [1]}})
    with pytest.raises(ValueError, match="strictement positif"):
        comparer(moteur, DepotSimule({"q": {1: True}}), ["q"], k=0)


# ── Offres non jugées ────────────────────────────────────────────────────────


def test_offres_non_jugees_comptees():
    """Le compte doit apparaître à côté du score, pas être passé sous silence.

    Un score bas obtenu sur des résultats majoritairement non jugés ne dit
    rien du système ; sans ce compte, rien ne le signalerait.
    """
    moteur = MoteurSimule({"q": {"S0": [1, 2, 99]}})
    depot = DepotSimule({"q": {1: True, 2: False}})

    (bilan,) = comparer(moteur, depot, ["q"], k=3).bilans

    assert bilan.non_jugees == 1
    assert bilan.couverture == pytest.approx(2 / 3)


def test_couverture_totale_quand_tout_est_juge():
    moteur = MoteurSimule({"q": {"S0": [1, 2]}})
    depot = DepotSimule({"q": {1: True, 2: False}})
    (bilan,) = comparer(moteur, depot, ["q"], k=2).bilans
    assert bilan.couverture == 1.0
    assert bilan.non_jugees == 0


def test_systeme_sans_resultat_ne_divise_pas_par_zero():
    moteur = MoteurSimule({"q": {"S0": [], "S1": [1]}})
    depot = DepotSimule({"q": {1: True}})
    bilans = {b.systeme: b for b in comparer(moteur, depot, ["q"], k=2).bilans}
    assert bilans["S0"].couverture == 1.0
    assert bilans["S0"].precision == 0.0


# ── Mesures ──────────────────────────────────────────────────────────────────


def test_classement_parfait_donne_les_scores_maximaux():
    moteur = MoteurSimule({"q": {"S1": [1, 2, 3]}})
    depot = DepotSimule({"q": {1: True, 2: True, 3: True}})

    (bilan,) = comparer(moteur, depot, ["q"], k=3).bilans

    assert bilan.precision == 1.0
    assert bilan.rappel == 1.0
    assert bilan.ndcg == pytest.approx(1.0)
    assert bilan.mrr == 1.0


def test_classement_inverse_penalise_le_ndcg_pas_la_precision():
    """La précision ignore l'ordre, le NDCG non — c'est leur complémentarité.

    Deux systèmes remontant les mêmes offres dans un ordre différent ont la
    même précision ; seul le NDCG distingue celui qui les place en tête.
    """
    depot = DepotSimule({"q": {1: True, 2: False, 3: False, 4: True}})
    tete = comparer(MoteurSimule({"q": {"S": [1, 4, 2, 3]}}), depot, ["q"], k=4).bilans[0]
    queue = comparer(MoteurSimule({"q": {"S": [2, 3, 1, 4]}}), depot, ["q"], k=4).bilans[0]

    assert tete.precision == queue.precision
    assert tete.ndcg > queue.ndcg
    assert tete.mrr > queue.mrr


def test_moyenne_sur_plusieurs_requetes():
    moteur = MoteurSimule({"a": {"S0": [1, 9]}, "b": {"S0": [9, 8]}})
    depot = DepotSimule({"a": {1: True, 9: False}, "b": {9: False, 8: False, 7: True}})

    (bilan,) = comparer(moteur, depot, ["a", "b"], k=2).bilans

    # a : 1 pertinent sur 2 -> 0.5 ; b : 0 sur 2 -> 0.0
    assert bilan.precision == pytest.approx(0.25)
    assert bilan.requetes == 2


# ── Écart à la référence ─────────────────────────────────────────────────────


def test_ecart_relatif_a_la_reference():
    moteur = MoteurSimule({"q": {"S0": [9, 8], "S1": [1, 9]}})
    depot = DepotSimule({"q": {1: True, 9: False, 8: False}})

    resultat = comparer(moteur, depot, ["q"], k=2)

    assert resultat.reference().systeme == "S0"
    assert resultat.ecart_relatif("S1") is None  # S0 a une precision nulle


def test_ecart_relatif_calculable_quand_la_reference_trouve():
    moteur = MoteurSimule({"q": {"S0": [1, 9], "S1": [1, 2]}})
    depot = DepotSimule({"q": {1: True, 2: True, 9: False}})

    resultat = comparer(moteur, depot, ["q"], k=2)

    # S0 : 0.5, S1 : 1.0 -> +100 %
    assert resultat.ecart_relatif("S1") == pytest.approx(1.0)


def test_ecart_negatif_rapporte_tel_quel():
    """Un resultat defavorable au semantique doit apparaitre, pas etre masque."""
    moteur = MoteurSimule({"q": {"S0": [1, 2], "S1": [9, 8]}})
    depot = DepotSimule({"q": {1: True, 2: True, 9: False, 8: False}})

    resultat = comparer(moteur, depot, ["q"], k=2)

    assert resultat.ecart_relatif("S1") == pytest.approx(-1.0)


def test_systeme_absent_donne_none():
    moteur = MoteurSimule({"q": {"S0": [1]}})
    resultat = comparer(moteur, DepotSimule({"q": {1: True}}), ["q"], k=1)
    assert resultat.ecart_relatif("S2") is None


# ── Restitution ──────────────────────────────────────────────────────────────


def test_tableau_markdown_bien_forme():
    moteur = MoteurSimule({"q": {"S0": [1], "S1": [1]}})
    resultat = comparer(moteur, DepotSimule({"q": {1: True}}), ["q"], k=1)

    tableau = tableau_markdown(resultat)
    lignes = tableau.splitlines()

    assert lignes[0].startswith("| Système |")
    assert "Precision@1" in lignes[0]
    assert lignes[1].startswith("|---")
    assert len(lignes) == 4  # entete + separateur + deux systemes


def test_avertissement_si_aucune_requete_evaluable():
    moteur = MoteurSimule({"q": {"S0": [1]}})
    resultat = comparer(moteur, DepotSimule({"q": {1: False}}), ["q"], k=1)

    messages = avertissements(resultat)
    assert any("Aucune requete evaluable" in m for m in messages)


def test_avertissement_si_trop_peu_de_requetes():
    """Un ecart mesure sur deux requetes n'est pas un resultat."""
    moteur = MoteurSimule({"a": {"S0": [1]}, "b": {"S0": [1]}})
    depot = DepotSimule({"a": {1: True}, "b": {1: True}})

    messages = avertissements(comparer(moteur, depot, ["a", "b"], k=1))
    assert any("interpretable" in m for m in messages)


def test_avertissement_si_couverture_faible():
    moteur = MoteurSimule({"q": {"S0": [1, 97, 98, 99]}})
    depot = DepotSimule({"q": {1: True}})

    messages = avertissements(comparer(moteur, depot, ["q"], k=4))
    assert any("sous-estime" in m for m in messages)


def test_pas_d_avertissement_de_couverture_si_tout_est_juge():
    classements = {f"q{i}": {"S0": [1, 2]} for i in range(6)}
    jugements = {f"q{i}": {1: True, 2: False} for i in range(6)}

    messages = avertissements(
        comparer(MoteurSimule(classements), DepotSimule(jugements), list(classements), k=2)
    )
    assert not any("sous-estime" in m for m in messages)


# ── Reference trop basse pour un pourcentage ─────────────────────────────────
#
# Constate lors du premier essai reel : S0 a 0.021, S1 a 0.333, et le rapport
# annoncait « 1500 % au-dessus ». Le chiffre etait juste et l'affirmation
# trompeuse : elle traduit un denominateur minuscule, pas un facteur quinze.


def test_ecart_relatif_tu_quand_la_reference_est_trop_basse():
    # S0 ne trouve qu'une offre pertinente, et seulement sur la derniere
    # requete : precision moyenne 0.111 / 6, soit 0.019.
    classements = {f"q{i}": {"S0": [9] * 9, "S1": [1, 2, 3]} for i in range(5)}
    classements["q5"] = {"S0": [9] * 8 + [1], "S1": [1, 2, 3]}
    jugements = {f"q{i}": {1: True, 2: True, 3: True, 9: False} for i in range(6)}

    resultat = comparer(
        MoteurSimule(classements),
        DepotSimule(jugements),
        list(classements),
        k=9,
        profondeur_annotation=9,
    )

    assert resultat.reference().precision < SEUIL_REFERENCE_INTERPRETABLE
    assert resultat.ecart_relatif("S1") is None


def test_ecart_absolu_reste_lisible_dans_ce_cas():
    """L'ecart absolu ne depend pas de la taille de la reference."""
    moteur = MoteurSimule({"q": {"S0": [9, 8, 7, 1], "S1": [1, 2, 9, 8]}})
    depot = DepotSimule({"q": {1: True, 2: True, 7: False, 8: False, 9: False}})

    resultat = comparer(moteur, depot, ["q"], k=4)

    assert resultat.ecart_absolu("S1") == pytest.approx(0.25)  # 0.50 - 0.25


def test_ecart_relatif_rendu_quand_la_reference_est_suffisante():
    moteur = MoteurSimule({"q": {"S0": [1, 9, 8, 7], "S1": [1, 2, 9, 8]}})
    depot = DepotSimule({"q": {1: True, 2: True, 7: False, 8: False, 9: False}})

    resultat = comparer(moteur, depot, ["q"], k=4)

    assert resultat.reference().precision == pytest.approx(0.25)
    assert resultat.ecart_relatif("S1") == pytest.approx(1.0)


def test_avertissement_si_la_reference_est_trop_basse():
    classements = {f"q{i}": {"S0": [9] * 9, "S1": [1]} for i in range(5)}
    classements["q5"] = {"S0": [9] * 8 + [1], "S1": [1]}
    jugements = {f"q{i}": {1: True, 9: False} for i in range(6)}

    messages = avertissements(
        comparer(
            MoteurSimule(classements),
            DepotSimule(jugements),
            list(classements),
            k=9,
            profondeur_annotation=9,
        )
    )
    assert any("ecart absolu" in m for m in messages)


# ── Systeme annonce mais non mesure ──────────────────────────────────────────


def test_avertissement_si_un_systeme_attendu_manque():
    """S2 n'existe que si des contraintes sont fournies.

    Sans ce signalement, un rapport annoncant trois systemes n'en chiffrait que
    deux, ce qui laisse croire que le troisieme a ete evalue.
    """
    classements = {f"q{i}": {"S0": [1, 2], "S1": [1, 2]} for i in range(6)}
    jugements = {f"q{i}": {1: True, 2: False} for i in range(6)}

    messages = avertissements(
        comparer(MoteurSimule(classements), DepotSimule(jugements), list(classements), k=2)
    )
    assert any("non evalue(s) : S2" in m for m in messages)


def test_aucun_avertissement_quand_les_trois_sont_mesures():
    classements = {f"q{i}": {"S0": [1, 2], "S1": [1, 2], "S2": [1, 2]} for i in range(6)}
    jugements = {f"q{i}": {1: True, 2: False} for i in range(6)}

    messages = avertissements(
        comparer(MoteurSimule(classements), DepotSimule(jugements), list(classements), k=2)
    )
    assert not any("non evalue" in m for m in messages)


# ── L'avertissement precede les chiffres ─────────────────────────────────────


def test_les_reserves_sont_disponibles_avant_le_tableau():
    """Un rapport de ce projet a deja ete versionne alors qu'il reposait sur
    des annotations de mise au point.

    Ses tableaux avaient toutes les apparences d'une mesure, et ses reserves
    figuraient plus bas — la ou l'on ne descend pas quand on a deja lu les
    chiffres. Le lecteur retient ce qu'il voit en premier, d'ou la banniere
    placee avant les resultats dans `scripts/evaluer.py`.

    Ce test verifie ce dont depend cette banniere : que les reserves soient
    calculables sans avoir a produire le tableau.
    """
    moteur = MoteurSimule({"q": {"S0": [1, 99], "S1": [1, 2]}})
    depot = DepotSimule({"q": {1: True, 2: True}})
    resultat = comparer(moteur, depot, ["q"], k=2)

    messages = avertissements(resultat)
    assert messages, "un echantillon d'une seule requete doit declencher une reserve"
    assert all(isinstance(m, str) and m.strip() for m in messages)
