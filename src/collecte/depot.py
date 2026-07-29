"""Persistance des offres et journalisation des essais de collecte.

L'invariant d'unicité est tenu par la base, via la contrainte UNIQUE sur
l'empreinte, et non par le code appelant. C'est le seul endroit où il résiste à
deux collectes concurrentes : un contrôle applicatif « je vérifie puis
j'insère » laisse toujours une fenêtre entre les deux opérations.

Le comptage inséré / ignoré s'obtient par `RETURNING` : PostgreSQL ne renvoie
que les lignes réellement écrites, donc la différence avec la taille du lot
donne exactement le nombre de doublons rejetés. C'est une mesure gratuite et
fiable, qu'on exploite ensuite comme signal de rendement pour l'agent de veille.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any, Iterable, Sequence

from .normalisation import Offre

logger = logging.getLogger(__name__)

# Au-delà, la requête devient lourde à préparer sans gain de débit notable.
TAILLE_LOT = 500

COLONNES = (
    "source_id", "empreinte", "intitule", "description", "entreprise",
    "code_rome", "type_contrat", "commune", "code_postal",
    "latitude", "longitude", "date_publication",
)


@dataclass(frozen=True)
class ResultatInsertion:
    """Bilan d'une insertion de lot."""

    inserees: int
    ignorees: int

    @property
    def recues(self) -> int:
        return self.inserees + self.ignorees

    @property
    def taux_doublons(self) -> float:
        return self.ignorees / self.recues if self.recues else 0.0

    def __str__(self) -> str:
        return (f"{self.inserees} inserees, {self.ignorees} ignorees "
                f"({self.taux_doublons:.1%} de doublons)")


def _valeurs(offre: Offre) -> tuple[Any, ...]:
    return (
        offre.source_id, offre.empreinte, offre.intitule, offre.description,
        offre.entreprise, offre.code_rome, offre.type_contrat, offre.commune,
        offre.code_postal, offre.latitude, offre.longitude, offre.date_publication,
    )


def _lots(elements: Sequence[Any], taille: int) -> Iterable[Sequence[Any]]:
    for debut in range(0, len(elements), taille):
        yield elements[debut:debut + taille]


class DepotOffres:
    """Accès en écriture et en lecture à la table `offre`.

    Reçoit une connexion déjà ouverte plutôt que de l'ouvrir lui-même : cela
    laisse l'appelant maîtriser la transaction, et rend la classe testable avec
    une connexion simulée.
    """

    def __init__(self, connexion: Any) -> None:
        self.connexion = connexion

    # ── Écriture ─────────────────────────────────────────────────────────────

    def enregistrer(self, offres: Sequence[Offre]) -> ResultatInsertion:
        """Insère un lot en ignorant les doublons, et compte ce qui est passé."""
        if not offres:
            return ResultatInsertion(0, 0)

        colonnes = ", ".join(COLONNES)
        gabarit = "(" + ", ".join(["%s"] * len(COLONNES)) + ")"
        total_inserees = 0

        with self.connexion.cursor() as curseur:
            for lot in _lots(offres, TAILLE_LOT):
                valeurs_plates: list[Any] = []
                for offre in lot:
                    valeurs_plates.extend(_valeurs(offre))

                sql = (
                    f"INSERT INTO offre ({colonnes}) VALUES "
                    + ", ".join([gabarit] * len(lot))
                    + " ON CONFLICT (empreinte) DO NOTHING RETURNING id"
                )
                curseur.execute(sql, valeurs_plates)
                total_inserees += len(curseur.fetchall())

        ignorees = len(offres) - total_inserees
        resultat = ResultatInsertion(total_inserees, ignorees)
        logger.info("enregistrement : %s", resultat)
        return resultat

    def journaliser_essai(
        self,
        requete: dict[str, Any],
        nb_offres_recues: int,
        nb_offres_neuves: int,
        cout_appels: int = 1,
        nb_pertinentes: int | None = None,
    ) -> None:
        """Consigne le rendement d'une requête.

        C'est la mémoire de l'agent de veille : sans ce journal, aucune
        politique adaptative n'est possible, puisqu'on ne saurait pas quelles
        requêtes rapportent.
        """
        with self.connexion.cursor() as curseur:
            curseur.execute(
                "INSERT INTO essai_collecte "
                "(requete, nb_offres_recues, nb_offres_neuves, nb_pertinentes, cout_appels) "
                "VALUES (%s, %s, %s, %s, %s)",
                (json.dumps(requete, ensure_ascii=False), nb_offres_recues,
                 nb_offres_neuves, nb_pertinentes, cout_appels),
            )

    # ── Lecture ──────────────────────────────────────────────────────────────

    def compter(self) -> int:
        with self.connexion.cursor() as curseur:
            curseur.execute("SELECT COUNT(*) FROM offre")
            ligne = curseur.fetchone()
            return int(ligne[0]) if ligne else 0

    def sans_vecteur(self, limite: int = 1000) -> list[tuple[int, str]]:
        """Offres restant à encoder, pour l'étape d'indexation.

        Renvoie (id, texte à encoder). Permet de reprendre un encodage
        interrompu sans tout recalculer — l'encodage est l'opération la plus
        coûteuse de la chaîne.
        """
        with self.connexion.cursor() as curseur:
            curseur.execute(
                "SELECT id, intitule, description FROM offre "
                "WHERE vecteur IS NULL ORDER BY id LIMIT %s",
                (limite,),
            )
            lignes = curseur.fetchall()

        resultats: list[tuple[int, str]] = []
        for identifiant, intitule, description in lignes:
            texte = intitule if not description else f"{intitule}\n{description[:1500]}"
            resultats.append((int(identifiant), texte))
        return resultats

    def rendement_par_requete(self) -> list[dict[str, Any]]:
        """Statistiques agrégées par requête, consommées par l'agent de veille."""
        with self.connexion.cursor() as curseur:
            curseur.execute(
                "SELECT requete, "
                "       COUNT(*)                    AS nb_essais, "
                "       SUM(cout_appels)            AS cout_total, "
                "       SUM(nb_offres_neuves)       AS neuves_total, "
                "       SUM(COALESCE(nb_pertinentes, 0)) AS pertinentes_total, "
                "       MAX(horodatage)             AS dernier_essai "
                "FROM essai_collecte GROUP BY requete"
            )
            lignes = curseur.fetchall()

        stats = []
        for requete, nb_essais, cout, neuves, pertinentes, dernier in lignes:
            cout = int(cout or 0)
            stats.append({
                "requete": requete if isinstance(requete, dict) else json.loads(requete),
                "nb_essais": int(nb_essais),
                "cout_total": cout,
                "neuves_total": int(neuves or 0),
                "pertinentes_total": int(pertinentes or 0),
                "rendement": (int(neuves or 0) / cout) if cout else 0.0,
                "dernier_essai": dernier,
            })
        return stats
