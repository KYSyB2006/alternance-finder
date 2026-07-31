"""Métriques de qualité d'un classement.

Ce module porte la crédibilité du projet : si ces fonctions sont fausses, tous
les chiffres publiés le sont aussi, sans que rien ne le signale. D'où le choix
d'implémentations courtes, vérifiables à la main, et couvertes par des tests
dont les valeurs attendues sont calculées indépendamment.

Toutes les métriques prennent une liste ordonnée d'identifiants — du plus
pertinent selon le système au moins pertinent — et l'ensemble des identifiants
jugés réellement pertinents par l'annotation humaine.

Convention sur k : `precision_at_k(resultats, pertinents, k)` regarde les k
premiers résultats. Si le système en renvoie moins que k, on ne complète pas
artificiellement : un système qui ne renvoie que 3 résultats sur 10 demandés
n'est pas pénalisé comme s'il avait proposé 7 mauvaises réponses, mais il ne
peut pas non plus atteindre une précision de 1 sur les 10 rangs.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence


def _tronquer(resultats: Sequence[int], k: int) -> Sequence[int]:
    if k <= 0:
        raise ValueError("k doit etre strictement positif")
    return resultats[:k]


def precision_at_k(resultats: Sequence[int], pertinents: Iterable[int], k: int) -> float:
    """Proportion de résultats pertinents parmi les k premiers.

    C'est la métrique principale du projet. Sur une recherche d'emploi, ce qui
    compte est la qualité de la première page : personne ne parcourt cinquante
    offres. Le dénominateur est k et non le nombre de résultats renvoyés —
    sinon un système ne renvoyant qu'un seul résultat, juste, obtiendrait 1.0
    et paraîtrait parfait.
    """
    tetes = _tronquer(resultats, k)
    pertinents = set(pertinents)
    return sum(1 for identifiant in tetes if identifiant in pertinents) / k


def recall_at_k(resultats: Sequence[int], pertinents: Iterable[int], k: int) -> float:
    """Part des offres pertinentes retrouvées dans les k premiers.

    Renvoie 0.0 quand aucune offre pertinente n'existe : la question « quelle
    proportion a-t-on retrouvée » n'a pas de réponse dans ce cas, et 0 est
    moins trompeur qu'une exception qui ferait sauter tout un lot de mesures.
    Ces requêtes sans référence doivent de toute façon être exclues de la
    moyenne, ce dont `moyenne_par_requete` se charge.
    """
    pertinents = set(pertinents)
    if not pertinents:
        return 0.0
    tetes = _tronquer(resultats, k)
    return sum(1 for identifiant in tetes if identifiant in pertinents) / len(pertinents)


def dcg_at_k(resultats: Sequence[int], pertinents: Iterable[int], k: int) -> float:
    """Gain cumulé actualisé, en pertinence binaire.

    Chaque résultat pertinent rapporte 1 / log2(rang + 1). L'actualisation
    traduit une réalité de lecture : une bonne offre en première position vaut
    davantage que la même en dixième, parce qu'elle a plus de chances d'être
    vue.
    """
    tetes = _tronquer(resultats, k)
    pertinents = set(pertinents)
    return sum(
        1.0 / math.log2(rang + 1)
        for rang, identifiant in enumerate(tetes, start=1)
        if identifiant in pertinents
    )


def ndcg_at_k(resultats: Sequence[int], pertinents: Iterable[int], k: int) -> float:
    """DCG rapporté au meilleur classement possible.

    La normalisation rend les requêtes comparables entre elles : une requête
    n'ayant que deux offres pertinentes ne peut pas atteindre le même DCG brut
    qu'une requête qui en compte vingt, alors que les deux systèmes peuvent
    être également bons.

    Le classement idéal place toutes les offres pertinentes en tête, dans la
    limite de k et du nombre réellement disponible.
    """
    # Validation explicite, alignée sur les autres métriques. Sans elle, un k
    # nul produisait un idéal vide, donc 0.0 — une valeur parfaitement
    # plausible dans un tableau comparatif, alors que precision, rappel et DCG
    # levaient une erreur sur la même entrée. Une métrique de classement qui
    # annonce 0.0 au lieu de signaler l'entrée invalide ferait conclure qu'un
    # système ne vaut rien, ce qui est plus coûteux qu'un arrêt franc.
    if k <= 0:
        raise ValueError("k doit etre strictement positif")

    pertinents = set(pertinents)
    if not pertinents:
        return 0.0

    # L'idéal est nécessairement non nul : `pertinents` n'est pas vide et k >= 1,
    # donc la somme compte au moins le terme de rang 1, qui vaut 1.0.
    ideal = sum(1.0 / math.log2(rang + 1) for rang in range(1, min(k, len(pertinents)) + 1))
    return dcg_at_k(resultats, pertinents, k) / ideal


def rang_reciproque(resultats: Sequence[int], pertinents: Iterable[int]) -> float:
    """Inverse du rang du premier résultat pertinent, 0 si aucun.

    Complète utilement la précision : elle répond à « en combien de temps
    l'utilisatrice trouve-t-elle quelque chose d'exploitable ». Deux systèmes
    à précision égale peuvent différer nettement sur ce point.
    """
    pertinents = set(pertinents)
    for rang, identifiant in enumerate(resultats, start=1):
        if identifiant in pertinents:
            return 1.0 / rang
    return 0.0


def moyenne_par_requete(
    mesures_par_requete: dict[str, float],
    requetes_ignorees: Iterable[str] = (),
) -> float:
    """Moyenne d'une métrique sur l'ensemble des requêtes.

    Les requêtes sans aucune offre pertinente sont exclues plutôt que comptées
    à zéro. Les inclure ferait baisser la moyenne de tous les systèmes de la
    même façon, sans rien mesurer de leur qualité respective — cela ne dit que
    l'incomplétude de l'annotation.
    """
    ignorees = set(requetes_ignorees)
    valeurs = [valeur for requete, valeur in mesures_par_requete.items() if requete not in ignorees]
    return sum(valeurs) / len(valeurs) if valeurs else 0.0
