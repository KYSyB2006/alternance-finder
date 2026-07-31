"""Constitution des lots à annoter et enregistrement des jugements.

Ce module produit la matière première de toute l'évaluation. Si les jugements
qu'il collecte sont biaisés, chaque chiffre publié ensuite l'est aussi, sans
que rien ne le signale — d'où le soin porté ici à deux points précis.

**L'aveugle est garanti côté serveur, pas côté navigateur.** La fusion et le
mélange ont lieu avant l'envoi : la réponse ne contient aucune trace du système
d'origine. Laisser le client mélanger aurait paru équivalent, mais la
provenance aurait alors voyagé dans la charge utile — visible dans n'importe
quel inspecteur réseau, et surtout présente dans les données. Un aveugle qui
repose sur le fait de ne pas regarder n'en est pas un.

**L'ordre est reproductible.** Le mélange est tiré d'une graine dérivée de la
requête, donc identique d'une session à l'autre. Recharger la page ne
redistribue pas les offres : sans cela, l'ordre d'apparition changerait à
chaque rechargement et le biais de position deviendrait impossible à écarter
comme explication d'un écart entre systèmes.

**La provenance n'est pas stockée**, et c'est délibéré. Les listes ordonnées de
chaque système se recalculent en rejouant la recherche ; seul le jugement
humain est irremplaçable. Ne conserver que lui évite qu'une annotation devienne
fausse le jour où le classement change.
"""

from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass
from typing import Any

# Nombre de résultats demandés à chaque système avant fusion. Au-delà, le lot
# devient trop long pour être jugé d'une traite, et la fatigue dégrade la
# qualité des jugements bien plus qu'un k plus large ne l'améliore.
PROFONDEUR_PAR_SYSTEME = 10


@dataclass(frozen=True)
class OffreAJuger:
    """Une offre présentée au jugement, dépouillée de sa provenance."""

    offre_id: int
    intitule: str
    entreprise: str | None
    commune: str | None
    deja_juge: bool | None = None  # None si pas encore annotée

    def en_dict(self) -> dict[str, Any]:
        return {
            "offre_id": self.offre_id,
            "intitule": self.intitule,
            "entreprise": self.entreprise,
            "commune": self.commune,
            "deja_juge": self.deja_juge,
        }


def _graine(requete: str) -> int:
    """Graine stable dérivée de la requête.

    `hash()` intégré ne convient pas : Python le randomise entre processus,
    donc l'ordre changerait à chaque redémarrage du serveur.
    """
    empreinte = hashlib.sha256(requete.encode("utf-8")).digest()
    return int.from_bytes(empreinte[:8], "big")


def constituer_lot(
    moteur: Any,
    requete: str,
    contraintes: Any = None,
    profondeur: int = PROFONDEUR_PAR_SYSTEME,
    jugements: dict[int, bool] | None = None,
) -> list[OffreAJuger]:
    """Fusionne les résultats de tous les systèmes, dédoublonne et mélange.

    Une offre remontée par plusieurs systèmes n'apparaît qu'une fois : elle ne
    doit être jugée qu'une seule fois, et son jugement vaut ensuite pour tous
    les systèmes qui l'ont proposée. La faire juger deux fois inviterait à des
    réponses divergentes sur la même offre.
    """
    systemes = moteur.comparer(requete, contraintes, profondeur)

    vues: dict[int, OffreAJuger] = {}
    for resultats in systemes.values():
        for resultat in resultats:
            if resultat.offre_id in vues:
                continue
            vues[resultat.offre_id] = OffreAJuger(
                offre_id=resultat.offre_id,
                intitule=resultat.intitule,
                entreprise=resultat.entreprise,
                commune=resultat.commune,
                deja_juge=(jugements or {}).get(resultat.offre_id),
            )

    # Trier avant de mélanger : l'ordre de `dict` suit celui d'insertion, donc
    # celui des systèmes. Sans ce tri, la graine s'appliquerait à une séquence
    # déjà corrélée à la provenance, et le mélange partirait d'un ordre biaisé.
    lot = [vues[identifiant] for identifiant in sorted(vues)]
    random.Random(_graine(requete)).shuffle(lot)
    return lot


class DepotAnnotations:
    """Accès en base aux jugements humains."""

    def __init__(self, connexion: Any) -> None:
        self.connexion = connexion

    def enregistrer(self, requete: str, offre_id: int, pertinent: bool) -> None:
        """Enregistre un jugement, ou remplace le précédent.

        Revenir sur un jugement doit être possible : l'annotatrice affine ses
        critères en avançant, et l'empêcher de se corriger fige une erreur
        commise avant qu'elle ait vu l'ensemble du lot.
        """
        with self.connexion.cursor() as curseur:
            curseur.execute(
                "INSERT INTO annotation (requete, offre_id, pertinent) VALUES (%s, %s, %s) "
                "ON CONFLICT (requete, offre_id) DO UPDATE "
                "SET pertinent = EXCLUDED.pertinent, annote_le = NOW()",
                (requete, offre_id, pertinent),
            )

    def jugements(self, requete: str) -> dict[int, bool]:
        """Jugements déjà rendus pour cette requête."""
        with self.connexion.cursor() as curseur:
            curseur.execute(
                "SELECT offre_id, pertinent FROM annotation WHERE requete = %s",
                (requete,),
            )
            return {int(identifiant): bool(pertinent) for identifiant, pertinent in curseur}

    def supprimer(self, requete: str, offre_id: int) -> None:
        """Retire un jugement, pour laisser l'offre en attente.

        Distinct de « non pertinent » : une offre qu'on ne sait pas juger ne
        doit pas être comptée comme jugée non pertinente, sans quoi
        l'indécision se transforme en verdict.
        """
        with self.connexion.cursor() as curseur:
            curseur.execute(
                "DELETE FROM annotation WHERE requete = %s AND offre_id = %s",
                (requete, offre_id),
            )

    def requetes_annotees(self) -> list[dict[str, Any]]:
        """Requêtes déjà commencées, avec leur avancement."""
        with self.connexion.cursor() as curseur:
            curseur.execute(
                "SELECT requete, COUNT(*), COUNT(*) FILTER (WHERE pertinent), MAX(annote_le) "
                "FROM annotation GROUP BY requete ORDER BY MAX(annote_le) DESC"
            )
            return [
                {
                    "requete": requete,
                    "jugees": int(total),
                    "pertinentes": int(pertinentes),
                    "derniere": derniere.isoformat() if derniere else None,
                }
                for requete, total, pertinentes, derniere in curseur.fetchall()
            ]

    def total(self) -> int:
        with self.connexion.cursor() as curseur:
            curseur.execute("SELECT COUNT(*) FROM annotation")
            ligne = curseur.fetchone()
            return int(ligne[0]) if ligne else 0
