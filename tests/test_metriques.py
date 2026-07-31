"""Tests des métriques d'évaluation.

Les valeurs attendues sont calculées à la main dans les commentaires, sans
réutiliser le code testé : un test qui rejoue la même formule que
l'implémentation ne prouve rien, il confirme seulement que le code fait ce
qu'il fait.
"""

import math
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from evaluation.metriques import (  # noqa: E402
    dcg_at_k,
    moyenne_par_requete,
    ndcg_at_k,
    precision_at_k,
    rang_reciproque,
    recall_at_k,
)

# ── precision@k ──────────────────────────────────────────────────────────────


def test_precision_tous_pertinents():
    assert precision_at_k([1, 2, 3], {1, 2, 3}, k=3) == 1.0


def test_precision_aucun_pertinent():
    assert precision_at_k([1, 2, 3], {9}, k=3) == 0.0


def test_precision_partielle():
    # 2 pertinents (1 et 3) parmi les 4 premiers -> 2/4
    assert precision_at_k([1, 8, 3, 9], {1, 3}, k=4) == 0.5


def test_precision_ignore_au_dela_de_k():
    # Le pertinent est en 4e position, hors du top 3
    assert precision_at_k([8, 9, 7, 1], {1}, k=3) == 0.0


def test_precision_denominateur_est_k_pas_le_nombre_renvoye():
    """Un système renvoyant 1 seul résultat juste ne doit pas obtenir 1.0.

    Sinon un moteur ultra-prudent, ne proposant qu'une réponse, paraîtrait
    parfait alors qu'il rate tout le reste.
    """
    assert precision_at_k([1], {1, 2, 3}, k=10) == 0.1


def test_precision_k_invalide():
    with pytest.raises(ValueError):
        precision_at_k([1], {1}, k=0)


# ── recall@k ─────────────────────────────────────────────────────────────────


def test_recall_complet():
    assert recall_at_k([1, 2], {1, 2}, k=2) == 1.0


def test_recall_partiel():
    # 1 retrouve sur 4 pertinents existants
    assert recall_at_k([1, 8, 9], {1, 2, 3, 4}, k=3) == 0.25


def test_recall_sans_pertinents_vaut_zero():
    """Aucune référence : la question n'a pas de réponse, 0 plutôt qu'une erreur."""
    assert recall_at_k([1, 2], set(), k=2) == 0.0


def test_recall_croit_avec_k():
    resultats, pertinents = [8, 9, 1, 2], {1, 2}
    assert recall_at_k(resultats, pertinents, k=2) == 0.0
    assert recall_at_k(resultats, pertinents, k=3) == 0.5
    assert recall_at_k(resultats, pertinents, k=4) == 1.0


# ── DCG ──────────────────────────────────────────────────────────────────────


def test_dcg_premier_rang():
    # 1/log2(2) = 1/1 = 1.0
    assert dcg_at_k([1], {1}, k=1) == pytest.approx(1.0)


def test_dcg_second_rang_vaut_moins():
    # 1/log2(3) = 1/1.58496 = 0.63093
    assert dcg_at_k([9, 1], {1}, k=2) == pytest.approx(0.63093, abs=1e-5)


def test_dcg_cumule_deux_pertinents():
    # rangs 1 et 3 : 1/log2(2) + 1/log2(4) = 1.0 + 0.5 = 1.5
    assert dcg_at_k([1, 9, 2], {1, 2}, k=3) == pytest.approx(1.5)


def test_dcg_penalise_le_mauvais_ordre():
    bon = dcg_at_k([1, 2, 9], {1, 2}, k=3)  # rangs 1,2
    mauvais = dcg_at_k([9, 1, 2], {1, 2}, k=3)  # rangs 2,3
    assert bon > mauvais


# ── NDCG ─────────────────────────────────────────────────────────────────────


def test_ndcg_classement_parfait():
    assert ndcg_at_k([1, 2, 9], {1, 2}, k=3) == pytest.approx(1.0)


def test_ndcg_classement_nul():
    assert ndcg_at_k([7, 8, 9], {1, 2}, k=3) == 0.0


def test_ndcg_borne_entre_0_et_1():
    for resultats in ([1, 2, 3], [3, 1, 2], [9, 8, 1], [1, 9, 8]):
        valeur = ndcg_at_k(resultats, {1, 2}, k=3)
        assert 0.0 <= valeur <= 1.0


def test_ndcg_valeur_intermediaire_calculee_a_la_main():
    # resultats [9, 1, 2], pertinents {1, 2}, k=3
    # DCG   = 1/log2(3) + 1/log2(4) = 0.63093 + 0.5      = 1.13093
    # ideal = 1/log2(2) + 1/log2(3) = 1.0     + 0.63093  = 1.63093
    # NDCG  = 1.13093 / 1.63093 = 0.69343
    assert ndcg_at_k([9, 1, 2], {1, 2}, k=3) == pytest.approx(0.69343, abs=1e-5)


def test_ndcg_sans_pertinents():
    assert ndcg_at_k([1, 2], set(), k=2) == 0.0


def test_ndcg_ideal_borne_par_k():
    """Cinq offres pertinentes mais k=2 : l'idéal ne porte que sur 2 rangs.

    Sans cette borne, un système parfait sur ses 2 premiers rangs obtiendrait
    moins de 1.0, ce qui rendrait la métrique inatteignable.
    """
    assert ndcg_at_k([1, 2], {1, 2, 3, 4, 5}, k=2) == pytest.approx(1.0)


def test_ndcg_compare_deux_systemes():
    pertinents = {10, 20, 30}
    meilleur = ndcg_at_k([10, 20, 99, 98, 30], pertinents, k=5)
    moins_bon = ndcg_at_k([99, 98, 10, 20, 30], pertinents, k=5)
    assert meilleur > moins_bon


# ── Rang réciproque ──────────────────────────────────────────────────────────


def test_rang_reciproque_premier():
    assert rang_reciproque([1, 2, 3], {1}) == 1.0


def test_rang_reciproque_troisieme():
    assert rang_reciproque([8, 9, 1], {1}) == pytest.approx(1 / 3)


def test_rang_reciproque_aucun():
    assert rang_reciproque([8, 9], {1}) == 0.0


def test_rang_reciproque_retient_le_premier_pertinent():
    assert rang_reciproque([8, 2, 1], {1, 2}) == 0.5


# ── Moyenne par requête ──────────────────────────────────────────────────────


def test_moyenne_simple():
    assert moyenne_par_requete({"a": 1.0, "b": 0.0}) == 0.5


def test_moyenne_exclut_les_requetes_ignorees():
    """Une requête sans référence ne mesure rien : l'inclure fausserait tout.

    Elle ferait baisser la moyenne de tous les systèmes identiquement, ce qui
    ne reflète que l'incomplétude de l'annotation.
    """
    mesures = {"a": 1.0, "b": 0.0, "sans_reference": 0.0}
    assert moyenne_par_requete(mesures, requetes_ignorees=["sans_reference"]) == 0.5


def test_moyenne_ensemble_vide():
    assert moyenne_par_requete({}) == 0.0


def test_moyenne_toutes_ignorees():
    assert moyenne_par_requete({"a": 1.0}, requetes_ignorees=["a"]) == 0.0


# ── Cohérence d'ensemble ─────────────────────────────────────────────────────


def test_precision_et_ndcg_s_accordent_sur_le_cas_parfait():
    resultats, pertinents = [1, 2, 3], {1, 2, 3}
    assert precision_at_k(resultats, pertinents, 3) == 1.0
    assert ndcg_at_k(resultats, pertinents, 3) == pytest.approx(1.0)
    assert recall_at_k(resultats, pertinents, 3) == 1.0
    assert rang_reciproque(resultats, pertinents) == 1.0


def test_ndcg_sensible_a_l_ordre_contrairement_a_la_precision():
    """Distinction essentielle entre les deux métriques.

    Deux classements contenant les mêmes offres aux mêmes k ont la même
    précision, mais des NDCG différents si l'ordre change. C'est pourquoi le
    projet publie les deux.
    """
    pertinents = {1, 2}
    a, b = [1, 2, 9, 8], [9, 8, 1, 2]
    assert precision_at_k(a, pertinents, 4) == precision_at_k(b, pertinents, 4)
    assert ndcg_at_k(a, pertinents, 4) > ndcg_at_k(b, pertinents, 4)


def test_dcg_coherent_avec_la_definition_manuelle():
    """Vérification indépendante sur un cas à trois pertinents."""
    resultats = [5, 1, 7, 2, 3]
    pertinents = {1, 2, 3}
    attendu = (1 / math.log2(3)) + (1 / math.log2(5)) + (1 / math.log2(6))
    assert dcg_at_k(resultats, pertinents, 5) == pytest.approx(attendu)


# ── Coherence du traitement des entrees invalides ────────────────────────────
#
# Les quatre metriques doivent reagir identiquement a un k invalide. Une seule
# d'entre elles renvoyait 0.0 la ou les autres levaient : dans un tableau
# comparatif S0/S1/S2, ce 0.0 se lit comme une mesure et fait conclure qu'un
# systeme ne vaut rien.


@pytest.mark.parametrize("k", [0, -1, -10])
@pytest.mark.parametrize(
    "metrique", [precision_at_k, recall_at_k, dcg_at_k, ndcg_at_k], ids=lambda f: f.__name__
)
def test_k_invalide_leve_pour_toutes_les_metriques(metrique, k):
    with pytest.raises(ValueError, match="strictement positif"):
        metrique([1, 2, 3], {1, 2}, k)


def test_ndcg_reste_valide_pour_k_minimal():
    """La correction ne doit pas rejeter k=1, qui est legitime."""
    assert ndcg_at_k([1, 2, 3], {1}, 1) == 1.0
    assert ndcg_at_k([9, 1], {1}, 1) == 0.0
