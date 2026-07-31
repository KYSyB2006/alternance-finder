"""Comparaison chiffrée des systèmes de recherche sur le jeu annoté.

C'est ici que le projet répond à sa question : le sémantique fait-il mieux que
les mots-clés, et de combien. Le module rejoue chaque requête annotée sur les
trois systèmes et confronte leurs classements aux jugements humains.

Trois choix méritent d'être explicités, parce qu'ils décident de ce que les
chiffres veulent dire.

**Les requêtes sans offre pertinente sont exclues.** Les compter à zéro ferait
baisser tous les systèmes de la même façon : cela ne mesurerait pas leur
qualité respective, seulement l'incomplétude de l'annotation.

**Les offres non jugées sont comptées comme non pertinentes**, faute de mieux —
c'est la convention en recherche d'information. Mais elle n'est valide que si
le jeu annoté couvre bien ce que les systèmes remontent. Le lot d'annotation
étant constitué de l'union des trois systèmes à une profondeur donnée, évaluer
au-delà de cette profondeur ferait juger un système sur des offres que personne
n'a regardées, et le pénaliserait pour avoir remonté des offres inconnues
plutôt que mauvaises. Le module refuse donc d'évaluer plus profond que
l'annotation, et **compte les offres non jugées** pour que la fiabilité de la
mesure se lise à côté du résultat.

**Aucun filtrage des résultats défavorables.** Si S1 fait moins bien que S0, le
rapport le dit. Une comparaison dont on ne publierait que les issues favorables
ne mesure rien.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from evaluation.metriques import (
    moyenne_par_requete,
    ndcg_at_k,
    precision_at_k,
    rang_reciproque,
    recall_at_k,
)

# En deçà, un rapport à la référence n'est plus interprétable : le
# dénominateur est si petit que l'écart relatif explose sans que la différence
# réelle soit spectaculaire. Une référence à 0,05 signifie que S0 place en
# moyenne une offre pertinente toutes les vingt positions — le comparer en
# pourcentage revient à mesurer un rapport de bruits.
SEUIL_REFERENCE_INTERPRETABLE = 0.05

# Les systèmes que le projet annonce comparer. Sert à signaler celui qui
# n'a pas été mesuré, plutôt que de le laisser disparaître du tableau.
SYSTEMES_ATTENDUS = ("S0", "S1", "S2")


@dataclass
class MesuresRequete:
    """Résultat d'un système sur une requête."""

    requete: str
    systeme: str
    precision: float
    rappel: float
    ndcg: float
    rang_reciproque: float
    non_jugees: int
    renvoyees: int

    @property
    def couverture(self) -> float:
        """Part des résultats effectivement jugés.

        Une couverture basse invalide la mesure plus sûrement qu'un mauvais
        score : elle signale qu'on mesure surtout l'absence d'annotation.
        """
        if not self.renvoyees:
            return 1.0
        return (self.renvoyees - self.non_jugees) / self.renvoyees


@dataclass
class BilanSysteme:
    """Moyennes d'un système sur l'ensemble des requêtes retenues."""

    systeme: str
    precision: float
    rappel: float
    ndcg: float
    mrr: float
    requetes: int
    non_jugees: int
    couverture: float
    detail: list[MesuresRequete] = field(default_factory=list)

    def en_dict(self) -> dict[str, Any]:
        return {
            "systeme": self.systeme,
            "precision": self.precision,
            "rappel": self.rappel,
            "ndcg": self.ndcg,
            "mrr": self.mrr,
            "requetes": self.requetes,
            "non_jugees": self.non_jugees,
            "couverture": self.couverture,
        }


@dataclass
class Comparaison:
    """Ce que produit une évaluation complète."""

    k: int
    bilans: list[BilanSysteme]
    requetes_evaluees: list[str]
    requetes_ignorees: list[str]

    def reference(self) -> BilanSysteme | None:
        """Le système de référence, S0, contre lequel les autres se mesurent."""
        return next((b for b in self.bilans if b.systeme == "S0"), None)

    def ecart_relatif(self, systeme: str, metrique: str = "precision") -> float | None:
        """Écart d'un système à la référence, en proportion.

        Renvoie None dès que la référence est trop basse pour que le rapport
        veuille dire quelque chose. Une référence nulle donnerait une division
        par zéro, mais le vrai piège est juste au-dessus : une référence à 0,02
        produit un « +1500 % » qui se lit comme un facteur quinze alors qu'il
        traduit seulement une référence qui n'a presque rien trouvé. L'écart
        absolu, lui, reste toujours lisible — d'où `ecart_absolu`.
        """
        base = self.reference()
        cible = next((b for b in self.bilans if b.systeme == systeme), None)
        if base is None or cible is None:
            return None
        valeur_base = getattr(base, metrique)
        if valeur_base < SEUIL_REFERENCE_INTERPRETABLE:
            return None
        return (getattr(cible, metrique) - valeur_base) / valeur_base

    def ecart_absolu(self, systeme: str, metrique: str = "precision") -> float | None:
        """Différence brute à la référence, toujours interprétable.

        Passer de 0,02 à 0,33 en précision est un fait ; dire « +1500 % » est
        une mise en scène de ce fait.
        """
        base = self.reference()
        cible = next((b for b in self.bilans if b.systeme == systeme), None)
        if base is None or cible is None:
            return None
        return getattr(cible, metrique) - getattr(base, metrique)


def _mesurer(
    requete: str,
    systeme: str,
    classement: list[int],
    pertinents: set[int],
    jugees: set[int],
    k: int,
) -> MesuresRequete:
    tetes = classement[:k]
    return MesuresRequete(
        requete=requete,
        systeme=systeme,
        precision=precision_at_k(tetes, pertinents, k),
        rappel=recall_at_k(tetes, pertinents, k),
        ndcg=ndcg_at_k(tetes, pertinents, k),
        rang_reciproque=rang_reciproque(tetes, pertinents),
        non_jugees=sum(1 for identifiant in tetes if identifiant not in jugees),
        renvoyees=len(tetes),
    )


def comparer(
    moteur: Any,
    depot_annotations: Any,
    requetes: list[str],
    k: int = 10,
    profondeur_annotation: int = 10,
    contraintes: Any = None,
) -> Comparaison:
    """Rejoue chaque requête sur tous les systèmes et confronte aux jugements.

    `k` ne peut pas dépasser `profondeur_annotation` : au-delà, les systèmes
    remonteraient des offres absentes du lot annoté, comptées non pertinentes
    faute d'avoir été regardées. Le classement mesurerait alors la couverture
    de l'annotation plutôt que la qualité des systèmes.
    """
    if k <= 0:
        raise ValueError("k doit etre strictement positif")
    if k > profondeur_annotation:
        raise ValueError(
            f"k={k} depasse la profondeur d'annotation ({profondeur_annotation}) : "
            "les offres au-dela n'ont jamais ete jugees et seraient comptees non "
            "pertinentes, ce qui mesurerait l'annotation et non les systemes"
        )

    par_systeme: dict[str, list[MesuresRequete]] = {}
    evaluees: list[str] = []
    ignorees: list[str] = []

    for requete in requetes:
        jugements = depot_annotations.jugements(requete)
        pertinents = {identifiant for identifiant, ok in jugements.items() if ok}
        jugees = set(jugements)

        # Sans offre pertinente, rappel et NDCG n'ont pas de sens : la question
        # « quelle proportion a-t-on retrouvee » n'a pas de reponse.
        if not pertinents:
            ignorees.append(requete)
            continue

        evaluees.append(requete)
        systemes = moteur.comparer(requete, contraintes, profondeur_annotation)
        for nom, resultats in systemes.items():
            classement = [r.offre_id for r in resultats]
            par_systeme.setdefault(nom, []).append(
                _mesurer(requete, nom, classement, pertinents, jugees, k)
            )

    bilans = []
    for nom in sorted(par_systeme):
        mesures = par_systeme[nom]
        renvoyees = sum(m.renvoyees for m in mesures)
        non_jugees = sum(m.non_jugees for m in mesures)
        bilans.append(
            BilanSysteme(
                systeme=nom,
                precision=moyenne_par_requete({m.requete: m.precision for m in mesures}),
                rappel=moyenne_par_requete({m.requete: m.rappel for m in mesures}),
                ndcg=moyenne_par_requete({m.requete: m.ndcg for m in mesures}),
                mrr=moyenne_par_requete({m.requete: m.rang_reciproque for m in mesures}),
                requetes=len(mesures),
                non_jugees=non_jugees,
                couverture=(renvoyees - non_jugees) / renvoyees if renvoyees else 1.0,
                detail=mesures,
            )
        )

    return Comparaison(
        k=k,
        bilans=bilans,
        requetes_evaluees=evaluees,
        requetes_ignorees=ignorees,
    )


def tableau_markdown(comparaison: Comparaison) -> str:
    """Rend la comparaison sous forme de tableau, prêt pour le rapport."""
    lignes = [
        f"| Système | Precision@{comparaison.k} | Rappel@{comparaison.k} "
        f"| NDCG@{comparaison.k} | MRR | Couverture |",
        "|---|---|---|---|---|---|",
    ]
    for bilan in comparaison.bilans:
        lignes.append(
            f"| {bilan.systeme} | {bilan.precision:.3f} | {bilan.rappel:.3f} "
            f"| {bilan.ndcg:.3f} | {bilan.mrr:.3f} | {bilan.couverture:.0%} |"
        )
    return "\n".join(lignes)


def avertissements(comparaison: Comparaison, seuil_couverture: float = 0.9) -> list[str]:
    """Réserves à afficher avec les chiffres, plutôt qu'en note de bas de page.

    Une mesure fragile présentée sans réserve est plus trompeuse qu'une mesure
    absente : elle a l'apparence d'un résultat.
    """
    messages = []

    if not comparaison.requetes_evaluees:
        messages.append(
            "Aucune requete evaluable : aucune offre n'a ete jugee pertinente. "
            "Annoter d'abord quelques requetes sur /annotation."
        )
        return messages

    if len(comparaison.requetes_evaluees) < 5:
        messages.append(
            f"Seulement {len(comparaison.requetes_evaluees)} requete(s) evaluee(s) : "
            "un ecart entre systemes n'est pas interpretable a cette echelle."
        )

    if comparaison.requetes_ignorees:
        messages.append(
            f"{len(comparaison.requetes_ignorees)} requete(s) ecartee(s), faute d'offre "
            "jugee pertinente : " + ", ".join(f"« {r} »" for r in comparaison.requetes_ignorees[:5])
        )

    mesures = {b.systeme for b in comparaison.bilans}
    absents = [s for s in SYSTEMES_ATTENDUS if s not in mesures]
    if absents:
        messages.append(
            f"Systeme(s) non evalue(s) : {', '.join(absents)}. S2 n'existe que si des "
            "contraintes sont fournies — sans elles, il n'a rien a appliquer et se "
            "confond avec S1."
        )

    reference = comparaison.reference()
    if reference is not None and reference.precision < SEUIL_REFERENCE_INTERPRETABLE:
        messages.append(
            f"La reference S0 n'atteint que {reference.precision:.3f} de precision. "
            "L'ecart relatif n'est pas rapporte : divise par un denominateur aussi "
            "petit, il afficherait un gain spectaculaire sans que la difference reelle "
            "le soit. Lire l'ecart absolu."
        )

    for bilan in comparaison.bilans:
        if bilan.couverture < seuil_couverture:
            messages.append(
                f"{bilan.systeme} : {bilan.couverture:.0%} de ses resultats sont juges "
                f"({bilan.non_jugees} non juge(s)). Les offres non jugees comptent comme "
                "non pertinentes, ce qui sous-estime ce systeme."
            )

    return messages
