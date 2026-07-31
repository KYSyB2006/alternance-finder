"""Encodage du corpus et écriture des vecteurs en base.

L'encodage est l'opération la plus coûteuse de la chaîne : sur quelques
milliers d'offres, elle se compte en minutes. Deux conséquences guident la
conception de ce module.

D'abord la **reprise** : le travail avance par lots, et chaque lot est écrit
avant de passer au suivant. Une interruption ne coûte que le lot en cours,
puisque `sans_vecteur` ne renvoie que ce qui reste à faire.

Ensuite la **traçabilité** : le nom du modèle est journalisé, parce qu'un
corpus encodé par deux modèles différents produirait des distances
incomparables entre elles — et l'erreur serait invisible dans les résultats.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Sequence
from dataclasses import dataclass

from collecte.depot import DepotOffres

from .encodeur import Encodeur

logger = logging.getLogger(__name__)


def est_degenere(vecteur: Sequence[float]) -> bool:
    """Vrai si le vecteur ne porte aucun signal exploitable.

    Un encodeur renvoie un vecteur nul quand le texte ne produit aucun trait
    connu — texte vide, ou entièrement hors du vocabulaire appris. Ce n'est pas
    une erreur : c'est l'aveu honnête qu'il n'y a rien à représenter.

    Le stocker, en revanche, en est une, car les deux dialectes ne s'accordent
    pas sur son traitement. La distance cosinus d'un vecteur nul est
    mathématiquement indéfinie — elle divise par une norme nulle :

        pgvector  ->  NaN, qui se classe en dernier
        repli     ->  1 - 0 = 1.0, qui se classe devant tout vecteur opposé

    Une même recherche limitée aux k premiers ne renvoie donc pas les mêmes
    offres selon le serveur, ce que toute l'abstraction `stockage_vectoriel`
    a justement pour objet d'éviter. Mieux vaut ne pas indexer une offre sans
    signal que la classer différemment d'une installation à l'autre.
    """
    return not any(vecteur)


@dataclass
class BilanIndexation:
    offres_encodees: int
    lots: int
    duree_secondes: float
    modele: str
    degenerees: int = 0

    @property
    def debit(self) -> float:
        """Offres par seconde. Sert à estimer le temps restant."""
        return self.offres_encodees / self.duree_secondes if self.duree_secondes else 0.0

    def __str__(self) -> str:
        texte = (
            f"{self.offres_encodees} offres encodees en {self.duree_secondes:.1f} s "
            f"({self.debit:.1f}/s, {self.lots} lot(s), modele {self.modele})"
        )
        if self.degenerees:
            texte += f" — {self.degenerees} non indexee(s), texte sans signal exploitable"
        return texte


class Indexeur:
    def __init__(self, depot: DepotOffres, encodeur: Encodeur, taille_lot: int = 200) -> None:
        self.depot = depot
        self.encodeur = encodeur
        self.taille_lot = taille_lot

    def indexer(self, maximum: int | None = None) -> BilanIndexation:
        """Encode les offres dépourvues de vecteur.

        `maximum` borne le travail d'une exécution, ce qui permet de tester la
        chaîne sur un échantillon avant de lancer le corpus entier.
        """
        debut = time.perf_counter()
        total = 0
        lots = 0
        degenerees = 0
        # Une offre dont le vecteur est degenere n'est pas ecrite, donc
        # `sans_vecteur` la renverra au tour suivant. Sans memoire des
        # tentatives, la boucle la re-encoderait indefiniment : elle
        # progresserait a chaque lot sans jamais vider la file.
        deja_tentees: set[int] = set()

        while True:
            restant = self.taille_lot
            if maximum is not None:
                restant = min(restant, maximum - total)
                if restant <= 0:
                    break

            # On demande plus large que le lot pour compenser les offres deja
            # tentees, qui occupent le debut de la file sans jamais en sortir.
            a_traiter = self.depot.sans_vecteur(limite=restant + len(deja_tentees))
            a_traiter = [(i, t) for i, t in a_traiter if i not in deja_tentees][:restant]
            if not a_traiter:
                break

            identifiants = [identifiant for identifiant, _ in a_traiter]
            textes = [texte for _, texte in a_traiter]

            vecteurs = self.encodeur.encoder(textes)
            self._verifier(vecteurs, attendus=len(textes))

            # strict=True : si les longueurs divergeaient malgre le controle
            # precedent, zip tronquerait en silence et associerait des
            # vecteurs aux mauvaises offres — corruption invisible.
            couples = list(zip(identifiants, vecteurs, strict=True))
            deja_tentees.update(identifiants)

            exploitables = [(i, v) for i, v in couples if not est_degenere(v)]
            ecartees = len(couples) - len(exploitables)
            if ecartees:
                degenerees += ecartees
                logger.warning(
                    "lot %d : %d offre(s) sans signal exploitable, laissees non indexees",
                    lots + 1,
                    ecartees,
                )

            if exploitables:
                self.depot.enregistrer_vecteurs(exploitables)
            total += len(exploitables)
            lots += 1
            logger.info("lot %d : %d offres encodees (total %d)", lots, len(exploitables), total)

        return BilanIndexation(
            offres_encodees=total,
            lots=lots,
            duree_secondes=time.perf_counter() - debut,
            modele=self.encodeur.nom,
            degenerees=degenerees,
        )

    def _verifier(self, vecteurs: list[list[float]], attendus: int) -> None:
        """Contrôles avant écriture.

        Une erreur de dimension détectée ici donne un message clair ; laissée
        passer, elle produirait une erreur PostgreSQL sur le type `vector`
        beaucoup plus difficile à relier à sa cause.
        """
        if len(vecteurs) != attendus:
            raise ValueError(
                f"l'encodeur a renvoye {len(vecteurs)} vecteurs pour {attendus} textes : "
                "l'ordre des resultats ne peut plus etre garanti"
            )
        dimension = self.encodeur.dimension
        for i, vecteur in enumerate(vecteurs):
            if len(vecteur) != dimension:
                raise ValueError(f"vecteur {i} de dimension {len(vecteur)}, attendu {dimension}")
