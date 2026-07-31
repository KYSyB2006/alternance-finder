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
        depot = DepotOffres(connexion)
        restant = depot.compter_sans_vecteur()
        if restant == 0:
            print("Toutes les offres ont deja un vecteur.")
            if not args.index:
                return 0
        else:
            print(f"{restant} offre(s) a encoder sur {depot.compter()}")

        encodeur = _encodeur(depot)
        if encodeur is None:
            return 1

        if restant:
            from indexation.indexeur import Indexeur

            bilan = Indexeur(depot, encodeur, taille_lot=200).indexer(maximum=args.maximum)
            print(f"  {bilan}")

        if args.index:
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


def _encodeur(depot):
    import os

    try:
        import sentence_transformers  # noqa: F401

        from indexation.encodeur import EncodeurTransformers

        modele = os.environ.get("MODELE_ENCODAGE")
        print("  encodeur : neuronal")
        return EncodeurTransformers(modele) if modele else EncodeurTransformers()
    except ImportError:
        pass

    try:
        from indexation.encodeur_tfidf import EncodeurTfidf
    except ImportError:
        print("Aucun encodeur : pip install -r requirements-ml.txt", file=sys.stderr)
        return None

    textes = [t for _, t in depot.sans_vecteur(limite=5000)]
    if not textes:
        with depot.connexion.cursor() as curseur:
            curseur.execute("SELECT intitule, description FROM offre LIMIT 5000")
            from collecte.normalisation import Offre

            textes = [
                Offre(source_id="", intitule=i or "", description=d).texte_a_encoder()
                for i, d in curseur.fetchall()
            ]
    print(f"  encodeur : TF-IDF ajuste sur {len(textes)} textes")
    return EncodeurTfidf(dimension=384).ajuster(textes)


if __name__ == "__main__":
    sys.exit(main())
