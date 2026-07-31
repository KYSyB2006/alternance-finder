#!/usr/bin/env python3
"""Recherche interactive en ligne de commande.

Point d'entrée le plus léger pour éprouver le moteur : ni serveur, ni
navigateur, juste une invite. Sert autant à la mise au point qu'à la
démonstration.

    python scripts/rechercher.py                          # mode interactif
    python scripts/rechercher.py -q "analyste de donnees" # une requête
    python scripts/rechercher.py -q "data" --comparer     # les trois systèmes

Options de filtrage (S2) :
    --alternance --niveau-max 3 --departements 90,25

Le choix de l'encodeur suit ce qui est disponible : le modèle neuronal s'il est
installé, TF-IDF sinon. Ce repli est annoncé au démarrage, parce qu'interpréter
des résultats sans savoir quel encodeur les a produits mènerait à des
conclusions fausses.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from collecte.depot import DepotOffres  # noqa: E402
from config import charger_env, parametres_pg  # noqa: E402
from recherche.filtres import Contraintes, Rythme  # noqa: E402
from recherche.moteur import MoteurRecherche  # noqa: E402

GRAS, ATTENUE, FIN = "\033[1m", "\033[2m", "\033[0m"


def construire_encodeur(connexion, verbeux: bool = True):
    """Choisit le meilleur encodeur disponible, et le dit.

    L'encodeur TF-IDF doit être ajusté sur le corpus : on le fait ici, une fois,
    à partir des textes déjà en base.
    """
    modele = os.environ.get("MODELE_ENCODAGE")
    try:
        import sentence_transformers  # noqa: F401

        from indexation.encodeur import EncodeurTransformers

        encodeur = EncodeurTransformers(modele) if modele else EncodeurTransformers()
        if verbeux:
            print(f"{ATTENUE}encodeur : {encodeur.nom} (neuronal){FIN}")
        return encodeur
    except ImportError:
        pass

    try:
        from indexation.encodeur_tfidf import EncodeurTfidf
    except ImportError:
        print(
            "Aucun encodeur disponible : installer scikit-learn ou sentence-transformers.",
            file=sys.stderr,
        )
        return None

    with connexion.cursor() as curseur:
        curseur.execute("SELECT intitule, description FROM offre LIMIT 5000")
        lignes = curseur.fetchall()
    if not lignes:
        print("Corpus vide : lancer d'abord scripts/collecter.py --enregistrer", file=sys.stderr)
        return None

    from collecte.normalisation import Offre

    corpus = [
        Offre(source_id="", intitule=i or "", description=d).texte_a_encoder() for i, d in lignes
    ]
    encodeur = EncodeurTfidf(dimension=384).ajuster(corpus)
    if verbeux:
        print(
            f"{ATTENUE}encodeur : {encodeur.nom} (lexical, repli — "
            f"sentence-transformers absent){FIN}"
        )
    return encodeur


def _expliquer_echec_connexion(erreur: Exception) -> None:
    """Traduit l'erreur PostgreSQL en action concrète.

    « fe_sendauth: no password supplied » ne dit pas qu'il manque un fichier
    .env — c'est pourtant la cause dans la quasi-totalité des cas au premier
    lancement.
    """
    texte = str(erreur)
    racine = Path(__file__).resolve().parents[1]
    print("\nBase injoignable.\n", file=sys.stderr)

    if "no password supplied" in texte or "fe_sendauth" in texte:
        if not (racine / ".env").exists():
            print(
                "Cause probable : le fichier .env est absent.\n"
                "  Copy-Item .env.example .env   puis renseigner PGPASSWORD.",
                file=sys.stderr,
            )
        else:
            print("Cause probable : PGPASSWORD n'est pas renseigne dans .env.", file=sys.stderr)
    elif "password" in texte or "authentication" in texte:
        print("Cause probable : mot de passe incorrect dans .env.", file=sys.stderr)
    elif "does not exist" in texte or "n'existe pas" in texte:
        print("Cause probable : la base n'a pas encore ete creee.", file=sys.stderr)
    else:
        print(f"Detail : {texte.strip().splitlines()[0]}", file=sys.stderr)

    print(
        "\nDiagnostic complet et correction guidee :\n  python scripts/initialiser.py --creer\n",
        file=sys.stderr,
    )


def afficher(titre: str, resultats) -> None:
    print(f"\n{GRAS}{titre}{FIN}")
    if not resultats:
        print(f"  {ATTENUE}aucun resultat{FIN}")
        return
    for r in resultats:
        lieu = f" — {r.commune}" if r.commune else ""
        boite = f" · {r.entreprise}" if r.entreprise else ""
        print(f"  {r.rang:>2}. [{r.score:.3f}] {r.intitule}{lieu}{ATTENUE}{boite}{FIN}")


def executer(moteur, requete, args) -> None:
    contraintes = Contraintes(
        alternance_uniquement=args.alternance,
        rythme=Rythme(args.rythme) if args.rythme else None,
        niveau_maximum=args.niveau_max,
        departements=frozenset(d.strip() for d in args.departements.split(","))
        if args.departements
        else None,
    )

    if args.comparer:
        for nom, resultats in moteur.comparer(requete, contraintes, args.k).items():
            libelle = {
                "S0": "S0 — mots-cles",
                "S1": "S1 — semantique",
                "S2": "S2 — semantique + filtres",
            }[nom]
            afficher(libelle, resultats)
        return

    if not contraintes.est_vide():
        afficher(
            "S2 — semantique + filtres", moteur.recherche_hybride(requete, contraintes, args.k)
        )
    else:
        afficher("S1 — semantique", moteur.recherche_semantique(requete, args.k))


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("-q", "--requete", help="requête ; sans elle, mode interactif")
    parser.add_argument("-k", type=int, default=10)
    parser.add_argument("--comparer", action="store_true", help="affiche les trois systèmes")
    parser.add_argument("--alternance", action="store_true")
    parser.add_argument("--rythme", choices=["apprentissage", "professionnalisation"])
    parser.add_argument("--niveau-max", type=int, dest="niveau_max")
    parser.add_argument("--departements", help="ex. 90,25,75")
    parser.add_argument("--verbeux", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO if args.verbeux else logging.WARNING, format="%(levelname)s %(message)s"
    )
    charger_env(Path(__file__).resolve().parents[1] / ".env")

    try:
        import psycopg
    except ImportError:
        print("psycopg absent : pip install 'psycopg[binary]'", file=sys.stderr)
        return 1

    try:
        connexion = psycopg.connect(**parametres_pg(), autocommit=True)
    except Exception as erreur:
        _expliquer_echec_connexion(erreur)
        return 1

    with connexion:
        total = DepotOffres(connexion).compter()
        if total == 0:
            print("Corpus vide : lancer scripts/collecter.py --enregistrer", file=sys.stderr)
            return 1
        print(f"{ATTENUE}{total} offres indexees{FIN}")

        encodeur = construire_encodeur(connexion)
        moteur = MoteurRecherche(connexion, encodeur)

        if args.requete:
            executer(moteur, args.requete, args)
            return 0

        print(f"\n{ATTENUE}Requête vide ou Ctrl-D pour quitter.{FIN}")
        while True:
            try:
                requete = input(f"\n{GRAS}recherche >{FIN} ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                return 0
            if not requete:
                return 0
            executer(moteur, requete, args)


if __name__ == "__main__":
    sys.exit(main())
