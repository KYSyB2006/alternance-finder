"""Mesure de l'agent de qualification, face aux annotations humaines.

Deux chiffres, jamais un seul
-----------------------------
Le taux d'accord se calcule **sur les seuls cas où l'agent a tranché**, et le
taux d'abstention à côté. Les fusionner en une exactitude unique effacerait
précisément l'arbitrage qui nous intéresse : un agent qui s'abstient sur 30 %
des cas mais s'accorde à 95 % sur le reste vaut mieux qu'un agent jamais
abstentionniste à 78 %, et une moyenne pondérée les rendrait indiscernables.

Le piège de l'abstention totale
-------------------------------
Un agent qui s'abstient partout affiche un accord de 100 % sur zéro cas. Le
chiffre est exact et l'agent inutile. C'est la même famille de défaut que le
« +1500 % » calculé sur une référence à 0,02 : une valeur juste, présentée de
façon trompeuse. `avertissements` la signale, et `couverture` la rend visible
dans le résultat lui-même.

Une comparaison approximative, et qui doit le dire
--------------------------------------------------
L'annotation dit « cette offre est pertinente **pour cette requête** ». La
qualification dit « cette offre convient **au profil** ». Ce ne sont pas les
mêmes questions. Le rapprochement retenu — une offre jugée pertinente pour au
moins une requête est réputée convenir — est une approximation défendable,
mais c'en est une, et l'ignorer ferait passer un désaccord de vocabulaire pour
une erreur de l'agent.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from agents.qualification import Verdict


@dataclass
class BilanQualification:
    """Ce que vaut l'agent, en deux chiffres qui ne se confondent pas."""

    accord: float
    abstention: float
    tranches: int
    abstenues: int
    justes: int
    faux_retenus: int
    faux_ecartes: int
    modele: str = "inconnu"

    @property
    def total(self) -> int:
        return self.tranches + self.abstenues

    @property
    def couverture(self) -> float:
        """Part des cas sur lesquels l'agent s'est prononcé."""
        return self.tranches / self.total if self.total else 0.0

    def __str__(self) -> str:
        return (
            f"accord {self.accord:.1%} sur {self.tranches} cas tranches, "
            f"abstention {self.abstention:.1%} ({self.abstenues}/{self.total})"
        )


def _attendu_par_offre(annotations: dict[str, dict[int, bool]]) -> dict[int, bool]:
    """Rabat les jugements par requête sur un jugement par offre.

    Une offre pertinente pour au moins une requête est réputée convenir au
    profil. Le choix penche volontairement du côté de l'inclusion : juger
    « ne convient pas » une offre qu'une requête a retenue serait plus grave
    que l'inverse, puisque cela écarterait une candidature possible.
    """
    attendu: dict[int, bool] = {}
    for jugements in annotations.values():
        for offre_id, pertinent in jugements.items():
            attendu[offre_id] = attendu.get(offre_id, False) or pertinent
    return attendu


def mesurer(
    qualifications: list[Any],
    annotations: dict[str, dict[int, bool]],
    modele: str = "inconnu",
) -> BilanQualification:
    """Confronte les verdicts aux jugements humains.

    Les offres qualifiées mais jamais annotées sont ignorées : sans référence,
    on ne peut ni confirmer ni infirmer le verdict, et les compter comme
    erreurs mesurerait l'incomplétude de l'annotation.
    """
    attendu = _attendu_par_offre(annotations)

    tranches = justes = abstenues = faux_retenus = faux_ecartes = 0

    for qualification in qualifications:
        if qualification.offre_id not in attendu:
            continue

        if qualification.verdict is Verdict.A_REVOIR:
            abstenues += 1
            continue

        tranches += 1
        predit_retenue = qualification.verdict is Verdict.RETENUE
        if predit_retenue == attendu[qualification.offre_id]:
            justes += 1
        elif predit_retenue:
            faux_retenus += 1
        else:
            faux_ecartes += 1

    total = tranches + abstenues
    return BilanQualification(
        accord=justes / tranches if tranches else 0.0,
        abstention=abstenues / total if total else 0.0,
        tranches=tranches,
        abstenues=abstenues,
        justes=justes,
        faux_retenus=faux_retenus,
        faux_ecartes=faux_ecartes,
        modele=modele,
    )


def avertissements(bilan: BilanQualification, minimum_tranches: int = 20) -> list[str]:
    """Réserves à publier avec les chiffres, pas en dessous.

    Chacune répond à une façon précise de se tromper en lisant le tableau.
    """
    messages = []

    if bilan.total == 0:
        return [
            "Aucun cas mesurable : les offres qualifiees n'ont pas ete annotees. "
            "Annoter d'abord sur /annotation."
        ]

    if bilan.tranches == 0:
        messages.append(
            "L'agent s'est abstenu sur la totalite des cas. Le taux d'accord affiche "
            "porte sur zero decision : il ne dit rien de sa qualite."
        )
    elif bilan.tranches < minimum_tranches:
        messages.append(
            f"Seulement {bilan.tranches} cas tranche(s) : un taux d'accord calcule sur si "
            "peu de decisions varie enormement d'un echantillon a l'autre."
        )

    if bilan.abstention > 0.5:
        messages.append(
            f"Abstention sur {bilan.abstention:.0%} des cas. L'agent renvoie donc la "
            "majorite du travail a l'humain, ce qui limite son interet meme si son "
            "accord est eleve."
        )

    if bilan.faux_retenus > bilan.faux_ecartes * 2 and bilan.faux_retenus > 2:
        messages.append(
            f"{bilan.faux_retenus} offre(s) retenue(s) a tort contre {bilan.faux_ecartes} "
            "ecartee(s) a tort : l'agent est trop permissif, et fait perdre du temps "
            "sur des offres inadaptees."
        )
    elif bilan.faux_ecartes > bilan.faux_retenus * 2 and bilan.faux_ecartes > 2:
        messages.append(
            f"{bilan.faux_ecartes} offre(s) ecartee(s) a tort contre {bilan.faux_retenus} "
            "retenue(s) a tort : l'agent est trop severe, et supprime des candidatures "
            "possibles — l'erreur la plus couteuse des deux."
        )

    return messages


def comparer_juges(bilans: list[BilanQualification]) -> str:
    """Tableau comparatif, avec les deux chiffres côte à côte.

    Un juge n'est meilleur qu'un autre que si l'on regarde les deux colonnes :
    gagner en accord en s'abstenant davantage n'est pas un progrès, c'est un
    déplacement du travail.
    """
    lignes = [
        "| Juge | Accord | Abstention | Cas tranchés | Retenues à tort | Écartées à tort |",
        "|---|---|---|---|---|---|",
    ]
    for bilan in bilans:
        lignes.append(
            f"| {bilan.modele} | {bilan.accord:.1%} | {bilan.abstention:.1%} "
            f"| {bilan.tranches} | {bilan.faux_retenus} | {bilan.faux_ecartes} |"
        )
    return "\n".join(lignes)
