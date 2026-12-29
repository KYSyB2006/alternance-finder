"""Abstraction du stockage vectoriel : pgvector ou tableau natif.

Le projet doit pouvoir s'installer sur un PostgreSQL standard comme sur un
serveur muni de pgvector. Les deux stockent la même chose — un vecteur
normalisé de dimension fixe — mais ne l'expriment pas dans le même SQL :

    pgvector   colonne vector(384)   distance :  vecteur <=> $1::vector
    tableau    colonne float8[]      similarite : SUM(a*b) via unnest

Sans cette abstraction, les requêtes SQL codent l'un des deux en dur et le
second chemin devient du code mort qui échoue à l'exécution. C'est exactement
ce qui s'était produit : les migrations proposaient un repli que ni le dépôt ni
le moteur ne savaient utiliser.

Le point qui rend l'unification possible : **les vecteurs sont normalisés à la
norme 1 en amont**. Pour deux vecteurs unitaires, la similarité cosinus égale
le produit scalaire, et la distance cosinus vaut 1 moins celui-ci. Les deux
backends peuvent donc exposer une même notion de « distance croissante », ce
qui laisse le reste du code identique.
"""

from __future__ import annotations

from collections.abc import Sequence
from enum import Enum
from typing import Any


class ModeVectoriel(str, Enum):
    PGVECTOR = "pgvector"
    TABLEAU = "tableau"


def pgvector_utilisable(connexion: Any) -> bool:
    """Indique si l'extension peut réellement être installée sur cette base.

    Le réflexe naturel — interroger `pg_available_extensions` — répond à une
    autre question : celle de savoir si le serveur *possède* l'extension, pas si
    l'utilisateur courant a le droit de l'installer. Or seul un superutilisateur
    peut créer l'extension `vector`.

    L'écart entre les deux n'est pas théorique. Sur une base hébergée, sur une
    base d'entreprise, ou simplement sur un compte applicatif correctement
    restreint, l'extension est présente et son installation refusée. Le code se
    croyait alors en mode pgvector, appliquait la migration 003a, et échouait
    sur un `permission denied` — après avoir écarté le repli qui, lui, aurait
    fonctionné.

    La seule réponse fiable est donc l'essai : on tente la création dans une
    transaction. Si elle aboutit, l'extension est utilisable et le travail est
    déjà fait ; sinon la transaction est annulée et la connexion reste saine,
    ce qui compte car un échec hors transaction laisserait la session dans un
    état abortif et ferait échouer toutes les requêtes suivantes.
    """
    try:
        with connexion.transaction():
            connexion.execute("CREATE EXTENSION IF NOT EXISTS vector")
        return True
    except Exception:  # noqa: BLE001 — droits refusés, extension absente, pilote tiers
        return False


def detecter(connexion: Any) -> ModeVectoriel:
    """Lit le type réel de la colonne plutôt que de se fier à un réglage.

    Un paramètre de configuration peut dériver du schéma sans que rien ne le
    signale ; le catalogue système, lui, dit la vérité.
    """
    with connexion.cursor() as curseur:
        curseur.execute(
            "SELECT udt_name FROM information_schema.columns "
            "WHERE table_name = 'offre' AND column_name = 'vecteur'"
        )
        ligne = curseur.fetchone()

    if not ligne:
        raise RuntimeError(
            "colonne « vecteur » absente : appliquer la migration 003a ou 003b "
            "(python scripts/initialiser.py --creer)"
        )
    return ModeVectoriel.PGVECTOR if ligne[0] == "vector" else ModeVectoriel.TABLEAU


class DialecteVectoriel:
    """Fragments SQL et conversions propres à un mode de stockage."""

    def __init__(self, mode: ModeVectoriel) -> None:
        self.mode = mode

    @property
    def natif(self) -> bool:
        return self.mode is ModeVectoriel.PGVECTOR

    # ── Écriture ─────────────────────────────────────────────────────────────

    def parametre(self, vecteur: Sequence[float]) -> Any:
        """Convertit un vecteur Python vers ce qu'attend le pilote.

        pgvector consomme un littéral textuel ; le tableau natif accepte
        directement une liste, que psycopg adapte en float8[].

        `repr` et non `f"{x:.6f}"`, qui était écrit ici auparavant : arrondir
        chaque composante à 10⁻⁶ — à l'écriture **comme** à l'interrogation —
        faisait diverger les scores des deux dialectes d'environ 5·10⁻⁷, assez
        pour que deux offres quasi ex æquo permutent d'un mode à l'autre. Le
        gain de place était nul (pgvector reparse le texte de toute façon) et
        la précision perdue, définitive. Il reste l'écart dû au stockage :
        pgvector range la colonne en `float4`, le repli en `float8` — ~10⁻⁷,
        irréductible, et c'est le départage de `moteur.py` qui le neutralise.
        """
        if self.natif:
            return "[" + ",".join(repr(float(x)) for x in vecteur) + "]"
        return [float(x) for x in vecteur]

    @property
    def transtypage(self) -> str:
        return "::vector" if self.natif else "::float8[]"

    def sql_maj_vecteur(self) -> str:
        return f"UPDATE offre SET vecteur = %s{self.transtypage} WHERE id = %s"

    # ── Lecture ──────────────────────────────────────────────────────────────

    def expression_distance(self, marqueur: str = "%s") -> str:
        """Expression SQL donnant une distance croissante avec la dissemblance.

        Zéro pour deux vecteurs identiques, dans les deux modes. Le repli
        calcule `1 - produit scalaire`, ce qui coïncide avec la distance
        cosinus puisque les vecteurs sont unitaires.

        `unnest` à deux arguments parcourt les deux tableaux en parallèle, ce
        qui évite d'avoir à indexer manuellement les composantes.
        """
        if self.natif:
            return f"(vecteur <=> {marqueur}::vector)"
        return (
            f"(1 - COALESCE((SELECT SUM(a * b) "
            f"FROM unnest(vecteur, {marqueur}::float8[]) AS t(a, b)), 0))"
        )

    def sql_recherche(self, colonnes: str, limite_marqueur: str = "%s") -> str:
        """Requête complète de plus proches voisins.

        L'expression de distance apparaît deux fois — dans la projection et
        dans le tri. PostgreSQL n'autorise pas à réutiliser un alias de SELECT
        dans ORDER BY lorsqu'il s'agit d'une expression indexable : la répéter
        est ce qui permet à l'index de s'appliquer.
        """
        distance = self.expression_distance()
        return (
            f"SELECT {colonnes}, {distance} AS distance "
            f"FROM offre WHERE vecteur IS NOT NULL "
            f"ORDER BY {distance} LIMIT {limite_marqueur}"
        )

    def parametres_recherche(self, vecteur: Sequence[float], limite: int) -> tuple:
        """Paramètres positionnels correspondant à `sql_recherche`."""
        valeur = self.parametre(vecteur)
        return (valeur, valeur, limite)

    def sql_index(self) -> str | None:
        """Instruction de création d'index, ou None si le mode n'en propose pas.

        Le repli n'a pas d'équivalent : la comparaison y est exhaustive. C'est
        la limite assumée de ce mode, et la raison de préférer pgvector dès que
        le corpus dépasse quelques milliers d'offres.
        """
        if self.natif:
            return (
                "CREATE INDEX IF NOT EXISTS idx_offre_vecteur "
                "ON offre USING hnsw (vecteur vector_cosine_ops)"
            )
        return None


def dialecte_pour(connexion: Any) -> DialecteVectoriel:
    return DialecteVectoriel(detecter(connexion))
