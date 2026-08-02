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
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from stockage_vectoriel import DialecteVectoriel, dialecte_pour

from .normalisation import Offre

logger = logging.getLogger(__name__)

# Au-delà, la requête devient lourde à préparer sans gain de débit notable.
TAILLE_LOT = 500

COLONNES = (
    "source",
    "source_id",
    "empreinte",
    "intitule",
    "description",
    "entreprise",
    "code_rome",
    "type_contrat",
    "commune",
    "code_postal",
    "latitude",
    "longitude",
    "date_publication",
    "url",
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
        return (
            f"{self.inserees} inserees, {self.ignorees} ignorees "
            f"({self.taux_doublons:.1%} de doublons)"
        )


def _valeurs(offre: Offre) -> tuple[Any, ...]:
    return (
        offre.source,
        offre.source_id,
        offre.empreinte,
        offre.intitule,
        offre.description,
        offre.entreprise,
        offre.code_rome,
        offre.type_contrat,
        offre.commune,
        offre.code_postal,
        offre.latitude,
        offre.longitude,
        offre.date_publication,
        offre.url,
    )


def _lots(elements: Sequence[Any], taille: int) -> Iterable[Sequence[Any]]:
    for debut in range(0, len(elements), taille):
        yield elements[debut : debut + taille]


class DepotOffres:
    """Accès en écriture et en lecture à la table `offre`.

    Reçoit une connexion déjà ouverte plutôt que de l'ouvrir lui-même : cela
    laisse l'appelant maîtriser la transaction, et rend la classe testable avec
    une connexion simulée.
    """

    def __init__(self, connexion: Any, dialecte: DialecteVectoriel | None = None) -> None:
        self.connexion = connexion
        # Detecte a la construction plutot qu'a chaque requete : le schema ne
        # change pas en cours d'execution, et l'interrogation du catalogue a
        # un cout non nul.
        self._dialecte = dialecte

    @property
    def dialecte(self) -> DialecteVectoriel:
        if self._dialecte is None:
            self._dialecte = dialecte_pour(self.connexion)
        return self._dialecte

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
        source: str = "france_travail",
    ) -> None:
        """Consigne le rendement d'une requête.

        C'est la mémoire de l'agent de veille : sans ce journal, aucune
        politique adaptative n'est possible, puisqu'on ne saurait pas quelles
        requêtes rapportent.
        """
        with self.connexion.cursor() as curseur:
            curseur.execute(
                "INSERT INTO essai_collecte "
                "(requete, nb_offres_recues, nb_offres_neuves, nb_pertinentes, "
                " cout_appels, source) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                (
                    json.dumps(requete, ensure_ascii=False),
                    nb_offres_recues,
                    nb_offres_neuves,
                    nb_pertinentes,
                    cout_appels,
                    source,
                ),
            )

    # ── Lecture ──────────────────────────────────────────────────────────────

    def compter_par_source(self) -> dict[str, int]:
        """Nombre d'offres par plateforme d'origine.

        Sert a decider ou depenser le quota : une plateforme qui n'apporte
        presque rien d'inedit ne merite pas la moitie des appels.
        """
        with self.connexion.cursor() as curseur:
            curseur.execute("SELECT source, COUNT(*) FROM offre GROUP BY source ORDER BY 2 DESC")
            return {source: int(n) for source, n in curseur.fetchall()}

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

        La construction du texte passe par `Offre.texte_a_encoder` plutôt que
        par une concaténation locale : c'est ce qui garantit que le texte
        encodé ici est identique à celui produit ailleurs, HTML retiré compris.
        Dupliquer cette logique reviendrait à encoder deux corpus légèrement
        différents selon le chemin emprunté.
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
            provisoire = Offre(source_id="", intitule=intitule or "", description=description)
            resultats.append((int(identifiant), provisoire.texte_a_encoder()))
        return resultats

    def enregistrer_vecteurs(self, vecteurs: Sequence[tuple[int, Sequence[float]]]) -> int:
        """Écrit les vecteurs calculés, par identifiant d'offre.

        Le format texte `[0.1,0.2,…]` est celui qu'attend pgvector en entrée ;
        il évite d'imposer l'adaptateur `pgvector.psycopg` à l'appelant, ce qui
        garde la couche de dépôt utilisable avec une connexion simulée.

        Renvoie le nombre de lignes mises à jour.
        """
        if not vecteurs:
            return 0

        misesajour = 0
        with self.connexion.cursor() as curseur:
            for lot in _lots(vecteurs, TAILLE_LOT):
                sql = self.dialecte.sql_maj_vecteur()
                for identifiant, vecteur in lot:
                    curseur.execute(sql, (self.dialecte.parametre(vecteur), identifiant))
                    misesajour += 1
        return misesajour

    def compter_sans_vecteur(self) -> int:
        with self.connexion.cursor() as curseur:
            curseur.execute("SELECT COUNT(*) FROM offre WHERE vecteur IS NULL")
            ligne = curseur.fetchone()
            return int(ligne[0]) if ligne else 0

    def rendement_par_requete(self) -> list[dict[str, Any]]:
        """Statistiques agrégées par requête, consommées par l'agent de veille."""
        with self.connexion.cursor() as curseur:
            curseur.execute(
                "SELECT requete, "
                "       source, "
                "       COUNT(*)                    AS nb_essais, "
                "       SUM(cout_appels)            AS cout_total, "
                "       SUM(nb_offres_neuves)       AS neuves_total, "
                "       SUM(COALESCE(nb_pertinentes, 0)) AS pertinentes_total, "
                # COUNT ignore les NULL : distingue « jamais qualifie » de
                # « qualifie, rien de pertinent ». Le SUM ci-dessus confond les
                # deux, et l'agent de veille ne saurait alors pas s'il doit
                # recompenser sur la pertinence ou se rabattre sur les offres
                # neuves — il choisirait le repli sans que rien ne le signale.
                "       COUNT(nb_pertinentes)       AS essais_qualifies, "
                "       MAX(horodatage)             AS dernier_essai "
                "FROM essai_collecte GROUP BY requete, source"
            )
            lignes = curseur.fetchall()

        stats = []
        for requete, source, nb_essais, cout, neuves, pertinentes, qualifies, dernier in lignes:
            cout = int(cout or 0)
            stats.append(
                {
                    "requete": requete if isinstance(requete, dict) else json.loads(requete),
                    "source": source,
                    "nb_essais": int(nb_essais),
                    "cout_total": cout,
                    "neuves_total": int(neuves or 0),
                    "pertinentes_total": int(pertinentes or 0),
                    "essais_qualifies": int(qualifies or 0),
                    "rendement": (int(neuves or 0) / cout) if cout else 0.0,
                    "dernier_essai": dernier,
                }
            )
        return stats
