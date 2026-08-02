#!/usr/bin/env python3
"""Collecte un lot d'offres et affiche les statistiques du corpus.

Premier point d'entrée exécutable du projet. Sert deux usages :

    python scripts/collecter.py --mots-cles "alternance data" --max 300
    python scripts/collecter.py --rejouer          # depuis le cache, sans quota
    python scripts/collecter.py --source labonnealternance --code-rome M1806
    python scripts/collecter.py --source adzuna --mots-cles "alternance data"

Le mode `--rejouer` relit le cache disque : il permet de travailler la
normalisation et la déduplication sans consommer un seul appel d'API, ce qui
est le mode de travail par défaut une fois le premier corpus constitué. Ce
cache est spécifique au format France Travail — `--rejouer` n'est donc valable
qu'avec `--source france_travail` (le défaut).

`--source` choisit la plateforme interrogée parmi celles ouvertes au projet
(voir `src/collecte/sources/`) : `france_travail` (défaut), `labonnealternance`
ou `adzuna`. Chacune garde ses propres paramètres pertinents — `--mots-cles`
n'a par exemple aucun effet sur La Bonne Alternance, qui ne recherche que par
code ROME, département, RNCP ou géolocalisation.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from collections import Counter
from dataclasses import asdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from collecte.client import CacheReponses, ClientFranceTravail, Requete  # noqa: E402
from collecte.depot import DepotOffres  # noqa: E402
from collecte.normalisation import dedupliquer, depuis_reponse_api  # noqa: E402
from collecte.sources.adzuna import SourceAdzuna  # noqa: E402
from collecte.sources.labonnealternance import SourceLaBonneAlternance  # noqa: E402
from config import charger_env, parametres_pg  # noqa: E402

SOURCES_DISPONIBLES = ("france_travail", "labonnealternance", "adzuna")


def statistiques(offres, doublons: int) -> None:
    total = len(offres) + doublons
    print(f"\n  Offres reçues        : {total}")
    print(f"  Doublons écartés     : {doublons}" + (f"  ({doublons / total:.1%})" if total else ""))
    print(f"  Offres uniques       : {len(offres)}")

    if not offres:
        return

    contrats = Counter(o.type_contrat or "non précisé" for o in offres)
    print("\n  Répartition par contrat")
    for contrat, n in contrats.most_common(5):
        print(f"    {contrat:<22} {n:>5}")

    romes = Counter(o.code_rome or "non précisé" for o in offres)
    print("\n  Répartition par code ROME")
    for rome, n in romes.most_common(5):
        print(f"    {rome:<22} {n:>5}")

    sans_description = sum(1 for o in offres if not o.description)
    sans_entreprise = sum(1 for o in offres if not o.entreprise)
    sans_geo = sum(1 for o in offres if o.latitude is None)
    print("\n  Complétude")
    print(
        f"    sans description       {sans_description:>5}  ({sans_description / len(offres):.1%})"
    )
    print(f"    sans entreprise        {sans_entreprise:>5}  ({sans_entreprise / len(offres):.1%})")
    print(f"    sans coordonnées GPS   {sans_geo:>5}  ({sans_geo / len(offres):.1%})")


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--mots-cles")
    parser.add_argument("--code-rome")
    parser.add_argument("--departement")
    parser.add_argument("--type-contrat")
    parser.add_argument("--publiee-depuis", type=int)
    parser.add_argument("--max", type=int, default=150)
    parser.add_argument(
        "--source",
        choices=SOURCES_DISPONIBLES,
        default="france_travail",
        help="plateforme interrogee (defaut : france_travail)",
    )
    parser.add_argument(
        "--rejouer", action="store_true", help="relit le cache au lieu d'appeler l'API"
    )
    parser.add_argument(
        "--enregistrer",
        action="store_true",
        help="persiste en base et journalise l'essai de collecte",
    )
    parser.add_argument("--verbeux", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO if args.verbeux else logging.WARNING,
        format="%(levelname)s %(message)s",
    )

    racine = Path(__file__).resolve().parents[1]
    charger_env(racine / ".env")
    cache = CacheReponses(racine / "data" / "cache")

    if args.rejouer and args.source != "france_travail":
        print(
            "--rejouer ne fonctionne qu'avec --source france_travail : le cache "
            "disque est ecrit dans le format de cette API (voir data/cache/).",
            file=sys.stderr,
        )
        return 1

    if args.rejouer:
        brutes = list(cache.rejouer())
        requete_journalisee = {"mode": "rejeu_cache"}
        cout_appels = 0  # un rejeu ne consomme rien : le rendement resterait fausse sinon
        print(f"Rejeu du cache : {len(brutes)} offres, aucun appel API consommé.")
        offres, doublons = dedupliquer([depuis_reponse_api(b) for b in brutes])
    elif args.source == "france_travail":
        identifiant = os.environ.get("FT_CLIENT_ID")
        secret = os.environ.get("FT_CLIENT_SECRET")
        if not identifiant or not secret:
            print(
                "FT_CLIENT_ID et FT_CLIENT_SECRET absents. "
                "Renseigner .env (voir .env.example), ou utiliser --rejouer.",
                file=sys.stderr,
            )
            return 1

        client = ClientFranceTravail(
            identifiant,
            secret,
            scope=os.environ.get("FT_SCOPE", "api_offresdemploiv2 o2dsoffre"),
            cache=cache,
        )
        requete = Requete(
            mots_cles=args.mots_cles,
            code_rome=args.code_rome,
            departement=args.departement,
            type_contrat=args.type_contrat,
            publiee_depuis=args.publiee_depuis,
        )
        brutes = client.collecter(requete, maximum=args.max)
        requete_journalisee = {k: v for k, v in asdict(requete).items() if v is not None}
        cout_appels = client.appels_consommes
        print(f"Collecte terminée : {client.appels_consommes} appel(s) API consommé(s).")
        offres, doublons = dedupliquer([depuis_reponse_api(b) for b in brutes])
    else:
        source = _construire_source(args.source)
        if not source.disponible:
            print(
                f"Identifiants absents pour --source {args.source}. "
                "Renseigner .env (voir .env.example).",
                file=sys.stderr,
            )
            return 1

        offres_normalisees = source.collecter(
            args.mots_cles or "",
            maximum=args.max,
            code_rome=args.code_rome,
            departement=args.departement,
            publiee_depuis=args.publiee_depuis,
        )
        requete_journalisee = {
            k: v
            for k, v in {
                "mots_cles": args.mots_cles,
                "code_rome": args.code_rome,
                "departement": args.departement,
                "publiee_depuis": args.publiee_depuis,
            }.items()
            if v is not None
        }
        cout_appels = source.appels_consommes
        print(f"Collecte terminée : {source.appels_consommes} appel(s) API consommé(s).")
        offres, doublons = dedupliquer(offres_normalisees)

    statistiques(offres, doublons)

    if args.enregistrer:
        code = enregistrer_en_base(offres, requete_journalisee, cout_appels, source=args.source)
        if code:
            return code

    if args.source == "france_travail":
        print(
            "\n  Le corpus brut est dans data/cache/. "
            "Relancer avec --rejouer pour retravailler sans quota."
        )
    return 0


def _construire_source(nom: str):
    """Instancie l'adaptateur correspondant à `--source`, depuis l'environnement.

    Séparé de `collecte.sources.depuis_environnement` — qui construit les
    trois sources d'un coup pour l'agent de veille — parce qu'ici l'appelant a
    explicitement choisi une seule plateforme via `--source` et doit obtenir
    un message d'erreur qui la nomme, pas une liste vide silencieuse.
    """
    if nom == "labonnealternance":
        return SourceLaBonneAlternance(os.environ.get("LBA_API_KEY"))
    if nom == "adzuna":
        return SourceAdzuna(os.environ.get("ADZUNA_APP_ID"), os.environ.get("ADZUNA_APP_KEY"))
    raise ValueError(f"source inconnue : {nom!r}")


def enregistrer_en_base(
    offres, requete_journalisee, cout_appels, source: str = "france_travail"
) -> int:
    """Persiste le lot et journalise l'essai.

    Le doublon intra-lot a déjà été filtré ; ce qui est compté ici est le
    doublon face au corpus déjà en base, qui est l'information utile pour
    régler la fréquence de collecte.
    """
    try:
        import psycopg
    except ImportError:
        print("\n  psycopg absent : pip install 'psycopg[binary]'", file=sys.stderr)
        return 1

    try:
        connexion = psycopg.connect(**parametres_pg(), autocommit=True)
    except Exception as erreur:
        print(
            f"\n  Base injoignable : {erreur}\n"
            "  Vérifier les variables PG* dans .env, et que la migration "
            "db/migrations/001_schema_initial.sql a été appliquée.",
            file=sys.stderr,
        )
        return 1

    with connexion:
        depot = DepotOffres(connexion)
        resultat = depot.enregistrer(offres)
        depot.journaliser_essai(
            requete=requete_journalisee,
            nb_offres_recues=len(offres),
            nb_offres_neuves=resultat.inserees,
            cout_appels=cout_appels,
            source=source,
        )
        total = depot.compter()

    print("\n  Enregistrement en base")
    print(f"    nouvelles offres       {resultat.inserees:>5}")
    print(
        f"    deja connues           {resultat.ignorees:>5}"
        + (f"  ({resultat.taux_doublons:.1%})" if resultat.recues else "")
    )
    print(f"    corpus total           {total:>5}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
