"""Agent de veille : choisir quelles requêtes de collecte lancer.

L'API expose plus de 300 000 offres avec des quotas d'appels. On ne peut donc
pas tout explorer : il faut choisir, à chaque cycle, un sous-ensemble de
requêtes sous contrainte de budget. C'est le problème que résout ce module.

Politique de règles, pas bandit
-------------------------------
Le cahier des charges reporte le bandit après la v1, et la raison tient à ce
qu'on peut réellement mesurer. Un bandit a besoin de nombreux tirages par bras
pour que ses estimations valent quelque chose ; avec quelques centaines de bras
et un budget de quelques dizaines d'appels par jour, la plupart des bras
resteraient tirés une ou deux fois. On mesurerait alors du bruit, en le
présentant comme un apprentissage.

Une politique de règles explicite est plus modeste et plus honnête : chaque
décision se justifie, et le critère de réussite — faire mieux qu'une liste fixe
à budget égal — reste vérifiable.

Trois règles
------------
1. **Exploiter** : ordonner par rendement historique.
2. **Explorer** : réserver une part fixe du budget aux requêtes jamais lancées.
   Sans cette réserve, une requête au bon rendement initial monopoliserait le
   budget et les autres ne seraient jamais essayées — l'agent resterait
   prisonnier de ses premiers tirages.
3. **Oublier la récence** : pénaliser ce qui vient d'être lancé. Ré-interroger
   un segment inchangé consomme du quota pour ne rapporter que des doublons.

La récompense
-------------
`nb_pertinentes / cout_appels` quand la qualification a tourné, sinon
`nb_offres_neuves / cout_appels`. Le choix est **global et explicite**, jamais
mélangé d'une requête à l'autre : deux récompenses de natures différentes ne se
comparent pas, et l'agent classerait alors des grandeurs sans commune mesure.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any


class ModeRecompense(str, Enum):
    PERTINENCE = "pertinence"
    NEUVES = "neuves"


# Part du budget réservée aux requêtes jamais lancées. Un tiers peut sembler
# beaucoup, mais l'espace de requêtes est vaste au regard du budget quotidien :
# à 10 % d'exploration, il faudrait des semaines avant que la moitié des bras
# ait été essayée une seule fois.
PART_EXPLORATION = 0.3

# En deçà, une requête relancée est jugée trop récente et voit son score
# décroître. Les offres d'alternance sont republiées par vagues : sous 24 h, un
# même segment renvoie très majoritairement ce qu'on a déjà.
FENETRE_FRAICHEUR_HEURES = 24.0

# Graine du melange d'exploration. Fixe, pour que deux planifications
# identiques donnent le meme plan : sans cela, on ne pourrait ni rejouer un
# cycle ni comparer deux politiques sur le meme historique.
GRAINE_EXPLORATION = 20260731


@dataclass(frozen=True)
class EtatRequete:
    """Ce que l'historique dit d'une requête candidate."""

    cle: str
    requete: dict[str, Any]
    nb_essais: int = 0
    cout_total: int = 0
    neuves_total: int = 0
    pertinentes_total: int = 0
    essais_qualifies: int = 0
    dernier_essai: datetime | None = None

    @property
    def jamais_lancee(self) -> bool:
        return self.nb_essais == 0

    def rendement(self, mode: ModeRecompense) -> float:
        """Récompense par appel consommé.

        Zéro pour une requête jamais lancée : son score viendra de la réserve
        d'exploration, pas d'une estimation qu'on n'a pas.
        """
        if self.cout_total <= 0:
            return 0.0
        numerateur = (
            self.pertinentes_total if mode is ModeRecompense.PERTINENCE else self.neuves_total
        )
        return numerateur / self.cout_total

    def facteur_fraicheur(self, maintenant: datetime, fenetre_heures: float) -> float:
        """Décote appliquée à une requête lancée récemment, entre 0 et 1.

        Croît linéairement depuis le dernier lancement : à zéro juste après,
        à un une fois la fenêtre écoulée. Une décote binaire aurait produit un
        effet de seuil arbitraire — deux requêtes lancées à une minute
        d'intervalle se seraient retrouvées de part et d'autre.
        """
        if self.dernier_essai is None:
            return 1.0
        dernier = self.dernier_essai
        if dernier.tzinfo is None:
            dernier = dernier.replace(tzinfo=timezone.utc)
        heures = (maintenant - dernier).total_seconds() / 3600.0
        if heures <= 0:
            return 0.0
        return min(1.0, heures / fenetre_heures)


def cle_requete(requete: dict[str, Any]) -> str:
    """Identifiant stable d'une requête, indépendant de l'ordre des clés."""
    return "|".join(f"{c}={requete[c]}" for c in sorted(requete) if requete[c] is not None)


def choisir_mode(etats: list[EtatRequete]) -> ModeRecompense:
    """Décide sur quoi récompenser, une fois pour toutes.

    Dès qu'un essai a été qualifié, la pertinence est le bon signal : c'est ce
    que le projet cherche à maximiser. Tant qu'aucun ne l'a été, `pertinentes`
    vaut zéro partout et classerait toutes les requêtes ex aequo — d'où le
    repli sur les offres neuves, qui est au moins observable.
    """
    if any(e.essais_qualifies > 0 for e in etats):
        return ModeRecompense.PERTINENCE
    return ModeRecompense.NEUVES


@dataclass
class Plan:
    """Ce que l'agent décide de lancer, et pourquoi."""

    exploitation: list[EtatRequete]
    exploration: list[EtatRequete]
    mode: ModeRecompense
    budget: int

    @property
    def requetes(self) -> list[dict[str, Any]]:
        return [e.requete for e in self.exploitation + self.exploration]

    def __str__(self) -> str:
        return (
            f"{len(self.exploitation)} exploitation + {len(self.exploration)} exploration "
            f"sur un budget de {self.budget} (recompense : {self.mode.value})"
        )


def construire_etats(
    candidates: list[dict[str, Any]], historique: list[dict[str, Any]]
) -> list[EtatRequete]:
    """Croise les requêtes envisagées avec ce que l'historique en dit.

    Une candidate absente de l'historique n'est pas une erreur : c'est
    exactement ce que la réserve d'exploration doit servir.
    """
    par_cle = {cle_requete(ligne["requete"]): ligne for ligne in historique}
    etats = []
    for candidate in candidates:
        cle = cle_requete(candidate)
        ligne = par_cle.get(cle)
        if ligne is None:
            etats.append(EtatRequete(cle=cle, requete=candidate))
            continue
        etats.append(
            EtatRequete(
                cle=cle,
                requete=candidate,
                nb_essais=ligne.get("nb_essais", 0),
                cout_total=ligne.get("cout_total", 0),
                neuves_total=ligne.get("neuves_total", 0),
                pertinentes_total=ligne.get("pertinentes_total", 0),
                essais_qualifies=ligne.get("essais_qualifies", 0),
                dernier_essai=ligne.get("dernier_essai"),
            )
        )
    return etats


def planifier(
    candidates: list[dict[str, Any]],
    historique: list[dict[str, Any]],
    budget: int,
    part_exploration: float = PART_EXPLORATION,
    fenetre_heures: float = FENETRE_FRAICHEUR_HEURES,
    maintenant: datetime | None = None,
) -> Plan:
    """Choisit les requêtes à lancer pour ce cycle.

    Le budget est exprimé en nombre de requêtes, pas en appels : une requête
    peut coûter plusieurs appels selon sa pagination, et ce coût n'est connu
    qu'après coup. Borner ce qu'on lance est la seule garantie applicable
    avant de lancer.
    """
    if budget <= 0:
        raise ValueError("le budget doit etre strictement positif")
    if not 0.0 <= part_exploration <= 1.0:
        raise ValueError("part_exploration doit etre comprise entre 0 et 1")

    maintenant = maintenant or datetime.now(timezone.utc)
    etats = construire_etats(candidates, historique)
    mode = choisir_mode(etats)

    connues = [e for e in etats if not e.jamais_lancee]
    inconnues = [e for e in etats if e.jamais_lancee]

    # Arrondi au supérieur : avec un budget de 1 et 30 % d'exploration, mieux
    # vaut essayer une requête neuve que de ne jamais rien explorer.
    place_exploration = min(len(inconnues), round(budget * part_exploration + 0.4999))
    place_exploitation = budget - place_exploration

    # Si l'exploitation n'a pas de quoi remplir sa part — peu de requêtes
    # connues — le reste revient a l'exploration plutot que d'etre perdu.
    if len(connues) < place_exploitation:
        place_exploration = min(len(inconnues), budget - len(connues))
        place_exploitation = len(connues)

    connues.sort(
        key=lambda e: (
            e.rendement(mode) * e.facteur_fraicheur(maintenant, fenetre_heures),
            -e.nb_essais,  # a egalite, preferer la moins souvent essayee
        ),
        reverse=True,
    )
    # Ordre reproductible mais disperse. Un simple tri par cle serait stable,
    # mais grouperait les requetes par code ROME : l'exploration epuiserait un
    # code entier avant d'en toucher un autre, et il faudrait des dizaines de
    # cycles avant de savoir quoi que ce soit du reste de la grille.
    #
    # On trie donc d'abord pour rendre l'ordre independant de la liste fournie,
    # puis on melange a graine fixe : deux appels identiques donnent le meme
    # plan, mais la couverture est repartie sur tout l'espace.
    inconnues.sort(key=lambda e: e.cle)
    random.Random(GRAINE_EXPLORATION).shuffle(inconnues)

    return Plan(
        exploitation=connues[:place_exploitation],
        exploration=inconnues[:place_exploration],
        mode=mode,
        budget=budget,
    )


def grille_candidates(
    codes_rome: list[str],
    mots_cles: list[str],
    departements: list[str] | None = None,
    publiee_depuis: int = 31,
) -> list[dict[str, Any]]:
    """Produit l'espace de requêtes, volontairement discrétisé.

    Quelques centaines de bras, pas des millions : un espace continu rendrait
    tout historique inexploitable, chaque requête n'étant alors jamais lancée
    deux fois et son rendement jamais estimable.
    """
    departements = departements or [None]
    grille = []
    for rome in codes_rome:
        for mots in mots_cles:
            for departement in departements:
                grille.append(
                    {
                        "code_rome": rome,
                        "mots_cles": mots,
                        "departement": departement,
                        "publiee_depuis": publiee_depuis,
                    }
                )
    return grille


def depuis_maintenant(heures: float) -> datetime:
    """Horodatage passé, utile aux tests et aux simulations."""
    return datetime.now(timezone.utc) - timedelta(hours=heures)
