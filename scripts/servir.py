#!/usr/bin/env python3
"""Lance l'interface web de recherche.

    python scripts/servir.py              # http://localhost:8000
    python scripts/servir.py --port 8080

Tout est préparé une fois au démarrage — connexion, encodeur ajusté sur le
corpus, moteur — puis réutilisé pour chaque requête. Charger un modèle
d'encodage prend plusieurs secondes : le faire à chaque recherche rendrait
l'interface inutilisable.

Le service échoue franchement au démarrage si la base est vide ou injoignable,
plutôt que de servir une page qui renverrait des erreurs à la première
recherche. Mieux vaut un message clair en console qu'une interface qui semble
fonctionner et ne trouve jamais rien.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE / "src"))
sys.path.insert(0, str(RACINE / "scripts"))

from indexer import obtenir_encodeur  # noqa: E402

from collecte.depot import DepotOffres  # noqa: E402
from config import charger_env, parametres_pg  # noqa: E402

VERT, JAUNE, FIN = "\033[92m", "\033[93m", "\033[0m"


def detecter_index_vectoriel(connexion) -> bool:
    """Indique si la colonne vecteur utilise pgvector ou le repli tableau.

    Détecté depuis le schéma réel plutôt que depuis un réglage : c'est la base
    qui fait foi, et une configuration qui aurait dérivé du schéma passerait
    autrement inaperçue.
    """
    with connexion.cursor() as curseur:
        curseur.execute(
            "SELECT udt_name FROM information_schema.columns "
            "WHERE table_name = 'offre' AND column_name = 'vecteur'"
        )
        ligne = curseur.fetchone()
    return bool(ligne) and ligne[0] == "vector"


def construire_encodeur(depot: DepotOffres, verbeux: bool = True):
    """L'encodeur du projet, recharge tel quel — jamais reajuste ici.

    Un reajustement definirait une autre base vectorielle, dans laquelle les
    vecteurs deja stockes ne veulent plus rien dire. Tant que le corpus ne
    bougeait pas, il retombait par chance sur la meme base et le defaut restait
    invisible ; il apparait des que la veille ajoute des offres.

    La construction elle-meme vit dans `indexer.obtenir_encodeur`, en un seul
    exemplaire pour les quatre points d'entree. Voir indexation.persistance.
    """
    return obtenir_encodeur(depot, verbeux=verbeux)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--hote", default="127.0.0.1")
    parser.add_argument("--verbeux", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO if args.verbeux else logging.WARNING, format="%(levelname)s %(message)s"
    )
    charger_env(RACINE / ".env")

    try:
        import psycopg
        import uvicorn
    except ImportError as erreur:
        manquant = str(erreur).split("'")[1] if "'" in str(erreur) else str(erreur)
        print(
            f"Dependance absente : {manquant}\n"
            "  pip install -r requirements.txt -r requirements-api.txt",
            file=sys.stderr,
        )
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

    depot = DepotOffres(connexion)
    total = depot.compter()
    if total == 0:
        print(
            "Corpus vide — la recherche ne renverrait rien.\n\n"
            "  python scripts/corpus_demo.py --vider     (jeu de demonstration)\n"
            "  python scripts/collecter.py --enregistrer (offres reelles)",
            file=sys.stderr,
        )
        return 1

    sans_vecteur = depot.compter_sans_vecteur()
    index = detecter_index_vectoriel(connexion)

    print(
        f"\n  corpus   : {total} offres"
        + (f" ({JAUNE}{sans_vecteur} sans vecteur{FIN})" if sans_vecteur else "")
    )
    print(f"  stockage : {'pgvector, index disponible' if index else 'tableau natif, sans index'}")

    encodeur = construire_encodeur(depot)
    if encodeur is None:
        return 1

    if sans_vecteur:
        print(
            f"  {JAUNE}note{FIN} : {sans_vecteur} offre(s) sans vecteur seront "
            "absentes des resultats semantiques\n"
            "         corriger avec : python scripts/corpus_demo.py"
        )

    from api import service
    from recherche.moteur import MoteurRecherche

    # La connexion est transmise en plus du moteur : l'annotation ecrit en
    # base, la recherche non. Sans elle, /annotation repond 503 au lieu
    # d'echouer au milieu d'un enregistrement.
    service.configurer(
        MoteurRecherche(connexion, encodeur),
        corpus=total,
        index_vectoriel=index,
        connexion=connexion,
    )

    print(f"\n  {VERT}Interface : http://{args.hote}:{args.port}{FIN}")
    print(f"  Documentation de l'API : http://{args.hote}:{args.port}/docs")
    print("  Ctrl-C pour arreter\n")

    uvicorn.run(
        service.app, host=args.hote, port=args.port, log_level="info" if args.verbeux else "warning"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
