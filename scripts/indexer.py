#!/usr/bin/env python3
"""Encode les offres qui n'ont pas encore de vecteur.

    python scripts/indexer.py              # encode tout ce qui reste
    python scripts/indexer.py --max 500    # se limite a un echantillon
    python scripts/indexer.py --index      # cree aussi l'index vectoriel

Separe de la collecte a dessein : l'encodage est l'operation la plus couteuse
de la chaine, et devoir tout recollecter parce qu'un encodage s'est interrompu
serait absurde. Le travail reprend la ou il s'etait arrete.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE / "src"))

from collecte.depot import DepotOffres  # noqa: E402
from config import charger_env, parametres_pg  # noqa: E402

JAUNE, VERT, FIN = "\033[93m", "\033[92m", "\033[0m"


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--max", type=int, dest="maximum")
    parser.add_argument(
        "--index", action="store_true", help="cree l'index vectoriel apres encodage"
    )
    parser.add_argument(
        "--reajuster",
        action="store_true",
        help="reajuste l'encodeur et reencode TOUT le corpus (voir indexation.persistance)",
    )
    parser.add_argument("--verbeux", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO if args.verbeux else logging.WARNING, format="%(levelname)s %(message)s"
    )
    charger_env(RACINE / ".env")

    try:
        import psycopg
    except ImportError:
        print("psycopg absent : pip install -r requirements.txt", file=sys.stderr)
        return 1

    try:
        connexion = psycopg.connect(**parametres_pg(), autocommit=True)
    except Exception as erreur:
        print(
            f"Base injoignable : {str(erreur).splitlines()[0]}\n\n"
            "  python scripts/initialiser.py --creer",
            file=sys.stderr,
        )
        return 1

    with connexion:
        return indexer_offres(
            DepotOffres(connexion),
            connexion,
            maximum=args.maximum,
            creer_index=args.index,
            reajuster=args.reajuster,
        )


def indexer_offres(
    depot,
    connexion,
    maximum: int | None = None,
    creer_index: bool = False,
    reajuster: bool = False,
) -> int:
    """Encode les offres sans vecteur, puis crée l'index si demandé.

    Extrait de `main` pour que `scripts/veiller.py --indexer` enchaîne la
    collecte et l'encodage dans **le même processus**. Une alternative aurait
    été de relancer ce script en sous-processus, mais sa sortie aurait alors
    écrit sur le vrai descripteur de fichier et contourné le `Tee` de la
    veille : l'indexation n'aurait laissé aucune trace dans `--log-fichier`,
    c'est-à-dire précisément dans le seul endroit qu'une tâche planifiée permet
    de consulter.

    Renvoie un code de sortie, 0 si tout s'est bien passé.
    """
    if reajuster:
        # Un nouvel ajustement définit une nouvelle base : les vecteurs déjà
        # stockés cessent d'y être comparables. Les garder produirait un corpus
        # mi-ancien mi-neuf dont les scores n'ont plus de sens — sans qu'aucune
        # erreur ne le signale. On les efface donc pour tout réencoder.
        with connexion.cursor() as curseur:
            curseur.execute("UPDATE offre SET vecteur = NULL")
        print(f"{JAUNE}Reajustement : tous les vecteurs sont a recalculer.{FIN}")

    restant = depot.compter_sans_vecteur()
    if restant == 0:
        print("Toutes les offres ont deja un vecteur.")
        if not creer_index:
            return 0
    else:
        print(f"{restant} offre(s) a encoder sur {depot.compter()}")

    encodeur = obtenir_encodeur(depot, reajuster=reajuster)
    if encodeur is None:
        return 1

    if restant:
        from indexation.indexeur import Indexeur

        bilan = Indexeur(depot, encodeur, taille_lot=200).indexer(maximum=maximum)
        print(f"  {bilan}")

    if creer_index:
        sql = depot.dialecte.sql_index()
        if sql is None:
            print(
                f"  {JAUNE}mode tableau : aucun index disponible{FIN}\n"
                "  la comparaison reste exhaustive (voir migration 003b)"
            )
        else:
            print("  construction de l'index vectoriel...")
            with connexion.cursor() as curseur:
                curseur.execute(sql)
            print(f"  {VERT}index cree{FIN}")

    return 0


# Au-delà, l'ajustement devient long sans que le vocabulaire gagne beaucoup.
# La limite est assumée, mais elle impose un `ORDER BY` : voir `_corpus_complet`.
PLAFOND_AJUSTEMENT = 5000


def _corpus_complet(depot) -> list[str]:
    """Tous les textes du corpus, pour ajuster l'encodeur.

    Ajuster sur `sans_vecteur` — ce que faisait cette fonction — revenait, dès
    la deuxième indexation, à construire l'espace vectoriel sur les seules
    offres neuves : une poignée de textes définissait la base dans laquelle
    tout le reste du corpus était censé vivre.

    `ORDER BY id` n'est pas cosmétique. Sans tri, un `LIMIT` rend un
    sous-ensemble que PostgreSQL n'est pas tenu de reproduire d'une exécution à
    l'autre. Passé 5 000 offres, deux ajustements successifs auraient donc pu
    voir deux corpus différents — donc produire deux espaces vectoriels
    différents, exactement ce que la conservation de l'encodeur évite.
    """
    from collecte.normalisation import Offre

    with depot.connexion.cursor() as curseur:
        curseur.execute(
            "SELECT intitule, description FROM offre ORDER BY id LIMIT %s",
            (PLAFOND_AJUSTEMENT,),
        )
        return [
            Offre(source_id="", intitule=i or "", description=d).texte_a_encoder()
            for i, d in curseur.fetchall()
        ]


def obtenir_encodeur(depot, reajuster: bool = False, verbeux: bool = True):
    """L'encodeur du projet — le seul point où il est construit.

    Quatre scripts en construisaient un chacun de leur côté : `indexer.py`,
    `servir.py`, `corpus_demo.py` et `rechercher.py`. Tant que tous
    réajustaient sur le corpus entier, ils retombaient par chance sur la même
    base (`random_state` fixé) et rien ne se voyait. Il a suffi que l'un
    d'entre eux change — ici, que trois rechargent l'encodeur conservé — pour
    que le quatrième encode ses requêtes dans un autre espace que celui des
    vecteurs stockés.

    D'où cette fonction unique. Y ajouter un cinquième chemin d'ajustement,
    c'est rouvrir le défaut.
    """
    import os

    def dire(message: str) -> None:
        if verbeux:
            print(message)

    try:
        import sentence_transformers  # noqa: F401

        from indexation.encodeur import EncodeurTransformers

        modele = os.environ.get("MODELE_ENCODAGE")
        dire("  encodeur : neuronal")
        # Un modèle pré-entraîné ne s'ajuste pas : il n'y a rien à conserver,
        # et le problème d'espaces divergents ne se pose pas.
        return EncodeurTransformers(modele) if modele else EncodeurTransformers()
    except ImportError:
        pass

    try:
        from indexation.encodeur_tfidf import EncodeurTfidf
    except ImportError:
        print("Aucun encodeur : pip install -r requirements-ml.txt", file=sys.stderr)
        return None

    from indexation.persistance import CHEMIN_DEFAUT, charger, enregistrer

    chemin = RACINE / CHEMIN_DEFAUT
    base = os.environ.get("PGDATABASE")
    if not reajuster:
        conserve = charger(
            chemin,
            attendu=EncodeurTfidf(dimension=384),
            base=base,
            taille_corpus=depot.compter(),
        )
        if conserve is not None:
            dire(f"  encodeur : {conserve.nom} (recharge depuis {CHEMIN_DEFAUT})")
            return conserve

    textes = _corpus_complet(depot)
    if not textes:
        print("Corpus vide : rien a ajuster.", file=sys.stderr)
        return None

    dire(f"  encodeur : TF-IDF ajuste sur {len(textes)} textes")
    encodeur = EncodeurTfidf(dimension=384).ajuster(textes)
    enregistrer(encodeur, chemin, base=base, ajuste_sur=len(textes))
    return encodeur


if __name__ == "__main__":
    sys.exit(main())
