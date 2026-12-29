#!/usr/bin/env python3
"""Lance un cycle de collecte piloté par l'agent de veille.

L'API impose un quota : on ne peut pas tout explorer. Ce script demande à
l'agent quelles requêtes lancer, les exécute, et journalise le résultat — c'est
ce journal qui alimentera la décision du cycle suivant.

    python scripts/veiller.py --budget 5                      # simulation, rien n'est lance
    python scripts/veiller.py --budget 5 --lancer             # collecte reellement
    python scripts/veiller.py --budget 5 --lancer --indexer   # collecte puis encode
    python scripts/veiller.py --historique                    # ce que l'agent a appris

Sans `--lancer`, le script affiche le plan sans consommer de quota. C'est le
mode par défaut, parce qu'un quota dépensé ne se récupère pas et qu'il vaut
mieux voir ce que l'agent compte faire avant qu'il ne le fasse.

Sources multiples
------------------
Le budget planifié par l'agent reste exprimé en nombre de requêtes (voir
`agents.veille.planifier`), pas en appels. Depuis l'ouverture aux sources
multiples, chaque requête planifiée est lancée contre **toutes** les
plateformes configurées (`collecte.sources.depuis_environnement`), pas une
seule : le coût réel d'un cycle est donc le budget multiplié par le nombre de
sources disponibles, pas égal au budget. C'est un choix — obtenir plus
d'offres inédites sur la même requête plutôt que d'élargir l'espace de
requêtes — pas un oubli.

Usage sans surveillance
-----------------------
Deux comportements n'existent que pour la tâche planifiée (voir
`scripts/enregistrer_veille.ps1`) :

- `--indexer` encode les offres neuves dans la foulée. Sans lui, une collecte
  automatisée reste sans effet visible : une offre sans vecteur est exclue de
  la recherche sémantique.
- Un cycle dont **aucun** appel n'aboutit sort avec le code 1. Un ordonnanceur
  ne lit que le code de sortie ; renvoyer 0 après une panne totale revenait à
  garantir qu'une veille morte ne serait jamais remarquée.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE / "src"))
sys.path.insert(0, str(RACINE / "scripts"))

from indexer import indexer_offres  # noqa: E402

from agents.veille import grille_candidates, planifier  # noqa: E402
from collecte.depot import DepotOffres  # noqa: E402
from collecte.normalisation import dedupliquer  # noqa: E402
from collecte.sources import depuis_environnement  # noqa: E402
from config import charger_env, parametres_pg  # noqa: E402

GRAS, ATTENUE, JAUNE, VERT, FIN = "\033[1m", "\033[2m", "\033[93m", "\033[92m", "\033[0m"


class Tee:
    """Ecrit simultanement sur un flux et un fichier.

    Une tache planifiee (Windows Task Scheduler, cron) ne conserve pas
    toujours la sortie console : sans capture explicite dans un fichier, un
    cycle qui echoue en silence ne laisse aucune trace a inspecter le
    lendemain.
    """

    def __init__(self, flux, fichier) -> None:
        self._flux = flux
        self._fichier = fichier

    def write(self, texte: str) -> int:
        self._fichier.write(texte)
        return self._flux.write(texte)

    def flush(self) -> None:
        self._fichier.flush()
        self._flux.flush()


# Espace de requêtes, volontairement restreint. Ces codes ROME couvrent les
# métiers data et informatique visés ; les élargir sans mesure diluerait le
# budget sur des segments dont on ne sait rien.
CODES_ROME = ["M1403", "M1805", "M1806", "M1802", "H1206"]
MOTS_CLES = [
    "alternance data",
    "apprentissage donnees",
    "alternance developpeur",
    "alternance statistiques",
    "alternance intelligence artificielle",
]
DEPARTEMENTS = [None, "90", "25", "21"]


def _decrire(requete: dict) -> str:
    morceaux = [str(requete.get("mots_cles") or "")]
    if requete.get("code_rome"):
        morceaux.append(requete["code_rome"])
    if requete.get("departement"):
        morceaux.append(f"dep. {requete['departement']}")
    return " · ".join(m for m in morceaux if m)


def _afficher_historique(stats: list[dict]) -> None:
    if not stats:
        print("\nAucun essai enregistre : l'agent n'a encore rien appris.\n")
        print("Lancer un premier cycle :  python scripts/veiller.py --budget 5 --lancer\n")
        return

    stats.sort(key=lambda s: s["rendement"], reverse=True)
    qualifies = sum(s.get("essais_qualifies", 0) for s in stats)

    print(f"\n{GRAS}Ce que l'agent a appris{FIN}  ·  {len(stats)} requete(s) essayee(s)\n")
    print(f"  {'requete':<44} {'essais':>6} {'appels':>7} {'neuves':>7} {'rendement':>10}")
    for s in stats[:20]:
        print(
            f"  {_decrire(s['requete'])[:42]:<44} {s['nb_essais']:>6} "
            f"{s['cout_total']:>7} {s['neuves_total']:>7} {s['rendement']:>10.2f}"
        )

    print()
    if qualifies:
        print(f"{ATTENUE}  recompense : pertinence ({qualifies} essai(s) qualifie(s)){FIN}")
    else:
        print(
            f"{ATTENUE}  recompense : offres neuves — aucune qualification enregistree.{FIN}\n"
            f"{ATTENUE}  Le rendement mesure donc le volume decouvert, pas sa pertinence.{FIN}"
        )


def principal() -> int:
    analyseur = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    analyseur.add_argument("--budget", type=int, default=5, help="requetes a lancer ce cycle")
    analyseur.add_argument(
        "--lancer",
        action="store_true",
        help="execute reellement la collecte (consomme du quota)",
    )
    analyseur.add_argument("--historique", action="store_true", help="affiche ce qui a ete appris")
    analyseur.add_argument("--max", type=int, default=150, help="offres maximum par requete")
    analyseur.add_argument(
        "--indexer",
        action="store_true",
        help="encode les offres neuves dans la foulee (sinon elles restent invisibles en S1/S2)",
    )
    analyseur.add_argument("--log-fichier", type=Path, help="ecrit aussi la sortie dans ce fichier")
    arguments = analyseur.parse_args()

    if not arguments.log_fichier:
        return _executer(arguments)

    arguments.log_fichier.parent.mkdir(parents=True, exist_ok=True)
    flux_origine = sys.stdout
    erreur_origine = sys.stderr
    with open(arguments.log_fichier, "a", encoding="utf-8") as fichier_log:
        # Les deux flux vers le meme fichier : un cycle qui echoue avant le
        # premier print() normal (connexion base injoignable, par exemple)
        # ecrit uniquement sur stderr — sans cette ligne, ce genre d'echec
        # reste invisible dans le journal, ce qui video l'interet meme de
        # --log-fichier pour une tache planifiee sans console.
        sys.stdout = Tee(flux_origine, fichier_log)
        sys.stderr = Tee(erreur_origine, fichier_log)
        try:
            return _executer(arguments)
        finally:
            sys.stdout = flux_origine
            sys.stderr = erreur_origine


def _executer(arguments: argparse.Namespace) -> int:
    charger_env(RACINE / ".env")

    try:
        import psycopg
    except ImportError:
        print("psycopg absent : pip install -r requirements.txt", file=sys.stderr)
        return 2

    try:
        connexion = psycopg.connect(**parametres_pg(), autocommit=True, connect_timeout=5)
    except Exception as erreur:
        print(f"\nBase injoignable : {str(erreur).splitlines()[0]}", file=sys.stderr)
        print("\nDiagnostic :  python scripts/initialiser.py --creer\n", file=sys.stderr)
        return 1

    with connexion:
        depot = DepotOffres(connexion)
        historique = depot.rendement_par_requete()

        if arguments.historique:
            _afficher_historique(historique)
            return 0

        candidates = grille_candidates(CODES_ROME, MOTS_CLES, DEPARTEMENTS)
        try:
            plan = planifier(candidates, historique, budget=arguments.budget)
        except ValueError as erreur:
            print(f"\n{erreur}\n", file=sys.stderr)
            return 2

        print(f"\n{GRAS}Plan de collecte{FIN}  ·  {plan}")
        print(
            f"{ATTENUE}  {len(candidates)} requetes candidates, "
            f"{len(historique)} deja essayee(s){FIN}\n"
        )

        if plan.exploitation:
            print(f"  {GRAS}Exploitation{FIN}  — meilleurs rendements observes")
            for etat in plan.exploitation:
                print(
                    f"    {_decrire(etat.requete)[:52]:<54} "
                    f"{ATTENUE}rendement {etat.rendement(plan.mode):.2f}{FIN}"
                )
        if plan.exploration:
            print(f"\n  {GRAS}Exploration{FIN}  — jamais lancees")
            for etat in plan.exploration:
                print(f"    {_decrire(etat.requete)[:52]}")

        if not arguments.lancer:
            print(f"\n{JAUNE}Simulation : aucun appel effectue.{FIN}")
            print(
                f"Pour collecter reellement :  python scripts/veiller.py "
                f"--budget {arguments.budget} --lancer\n"
            )
            return 0

        # ── Exécution ────────────────────────────────────────────────────────
        sources = depuis_environnement()
        if not sources:
            print(
                "\nAucune source configuree. Renseigner au moins l'un de : "
                "FT_CLIENT_ID/FT_CLIENT_SECRET, LBA_API_KEY, "
                "ADZUNA_APP_ID/ADZUNA_APP_KEY dans .env\n",
                file=sys.stderr,
            )
            return 1

        print(f"\n{GRAS}Collecte{FIN}  ·  sources : {', '.join(s.nom for s in sources)}\n")
        total_neuves = 0
        # Un cycle entierement en echec renvoyait 0, donc « reussite » pour le
        # Planificateur Windows : des identifiants expires ou une API en panne
        # laissaient la tache verte indefiniment. On compte les tentatives et
        # celles qui aboutissent pour pouvoir distinguer les deux cas.
        tentatives = 0
        aboutissements = 0
        for etat in plan.exploitation + plan.exploration:
            for source in sources:
                tentatives += 1
                # `appels_consommes` est cumulatif sur la duree de vie de la
                # source : on releve avant et apres pour obtenir le cout de
                # cette requete seule. Journaliser le cumul fausserait tous
                # les rendements, en attribuant a chaque requete le cout de
                # toutes les precedentes.
                avant = source.appels_consommes
                try:
                    offres_brutes = source.collecter(
                        etat.requete.get("mots_cles") or "",
                        maximum=arguments.max,
                        code_rome=etat.requete.get("code_rome"),
                        departement=etat.requete.get("departement"),
                        publiee_depuis=etat.requete.get("publiee_depuis"),
                    )
                    cout = source.appels_consommes - avant
                except Exception as erreur:
                    # Un echec sur une requete/source ne doit pas perdre le
                    # travail des autres : on journalise et on poursuit.
                    print(
                        f"  {JAUNE}echec{FIN} [{source.nom}] {_decrire(etat.requete)[:36]} — "
                        f"{str(erreur).splitlines()[0][:50]}"
                    )
                    continue

                aboutissements += 1
                offres, _ = dedupliquer(offres_brutes)
                resultat = depot.enregistrer(offres)
                depot.journaliser_essai(
                    etat.requete,
                    nb_offres_recues=len(offres),
                    nb_offres_neuves=resultat.inserees,
                    cout_appels=cout,
                    source=source.nom,
                )
                total_neuves += resultat.inserees
                print(
                    f"  {VERT}ok{FIN}    [{source.nom:<16}] {_decrire(etat.requete)[:36]:<38} "
                    f"{len(offres):>4} recues, {resultat.inserees:>4} neuves, {cout} appel(s)"
                )

        print(f"\n{VERT}{total_neuves} offre(s) neuve(s) ajoutee(s).{FIN}")

        if tentatives and not aboutissements:
            # Le cas qui doit remonter : plus rien ne fonctionne. Un echec
            # partiel (une source sur trois) reste un cycle reussi — les
            # quotas et les coupures ponctuelles sont le regime normal de ces
            # API, et alerter dessus rendrait l'alerte inaudible.
            print(
                f"\nAucun des {tentatives} appels n'a abouti : identifiants, quota ou reseau.\n"
                "Rien n'a ete collecte — le cycle est signale en echec pour que "
                "l'ordonnanceur le montre.\n",
                file=sys.stderr,
            )
            return 1

        if not arguments.indexer:
            print(f"{ATTENUE}Indexer ensuite :  python scripts/indexer.py{FIN}\n")
            return 0

        if not total_neuves:
            print(f"{ATTENUE}Rien de neuf : indexation inutile.{FIN}\n")
            return 0

        # Sans cette etape, une collecte automatisee reste sans effet sur le
        # produit : une offre sans vecteur est exclue de la recherche
        # semantique (`WHERE vecteur IS NOT NULL`). Elle remonterait en S0,
        # dont la colonne `recherche_tsv` est generee par la base, mais pas en
        # S1 ni en S2 — c'est-a-dire pas la ou se joue l'interet du projet.
        print(f"\n{GRAS}Indexation des offres neuves{FIN}\n")
        return indexer_offres(depot, connexion)

    return 0


if __name__ == "__main__":
    raise SystemExit(principal())
