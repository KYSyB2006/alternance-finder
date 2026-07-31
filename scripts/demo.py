#!/usr/bin/env python3
"""Prépare une démonstration complète et lance l'interface.

Enchaîne les quatre étapes qu'il faut sinon lancer à la main — migrations,
corpus de démonstration, indexation, service HTTP — et s'arrête à la première
qui échoue en montrant son message.

    python scripts/demo.py                                  # base du projet (Docker)
    python scripts/base_ephemere.py -- python scripts/demo.py   # base jetable

La seconde forme ne demande aucune installation : `pip install pgserver` suffit,
et la base disparaît à l'arrêt. C'est le moyen le plus court d'essayer l'outil ;
ce n'est pas celui qu'il faut pour travailler, puisque rien n'est conservé.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]

VERT, ROUGE, ATTENUE, GRAS, FIN = "\033[92m", "\033[91m", "\033[2m", "\033[1m", "\033[0m"


def etape(numero: int, total: int, libelle: str, commande: list[str]) -> bool:
    """Lance une étape et rend la main à son message en cas d'échec.

    La sortie n'est affichée qu'en cas de problème : quatre scripts bavards
    enchaînés noieraient l'information utile. Mais la masquer entièrement
    rendrait l'échec indiagnosticable, d'où la restitution complète.
    """
    print(f"{ATTENUE}[{numero}/{total}]{FIN} {libelle}...", end=" ", flush=True)
    resultat = subprocess.run(
        [sys.executable, *commande], cwd=RACINE, capture_output=True, text=True
    )
    if resultat.returncode == 0:
        print(f"{VERT}ok{FIN}")
        return True

    print(f"{ROUGE}echec{FIN}\n")
    sortie = (resultat.stdout + resultat.stderr).strip()
    print(sortie or "(aucun message)")
    return False


def principal() -> int:
    analyseur = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    analyseur.add_argument("--port", type=int, default=8000)
    analyseur.add_argument(
        "--volume",
        type=int,
        default=200,
        help="offres generees ajoutees au corpus ecrit a la main (defaut : %(default)s)",
    )
    analyseur.add_argument(
        "--sans-service",
        action="store_true",
        help="prepare les donnees sans lancer le serveur",
    )
    arguments = analyseur.parse_args()

    etapes = [
        ("Base et migrations", ["scripts/initialiser.py", "--creer"]),
        (
            "Corpus de demonstration",
            ["scripts/corpus_demo.py", "--vider", "--volume", str(arguments.volume)],
        ),
        ("Indexation des offres", ["scripts/indexer.py"]),
    ]

    print(f"\n{GRAS}Preparation de la demonstration{FIN}\n")
    for numero, (libelle, commande) in enumerate(etapes, 1):
        if not etape(numero, len(etapes), libelle, commande):
            return 1

    if arguments.sans_service:
        print(f"\n{VERT}Donnees pretes.{FIN}  Lancer ensuite :  python scripts/servir.py\n")
        return 0

    adresse = f"http://127.0.0.1:{arguments.port}"
    print(f"\n{VERT}Pret.{FIN}\n")
    print(f"  Recherche   {adresse}/")
    print(f"  Annotation  {adresse}/annotation")
    print(f"\n{ATTENUE}  Ctrl-C pour arreter.{FIN}\n")

    try:
        return subprocess.call(
            [sys.executable, "scripts/servir.py", "--port", str(arguments.port)], cwd=RACINE
        )
    except KeyboardInterrupt:
        print("\nArret.\n")
        return 0


if __name__ == "__main__":
    raise SystemExit(principal())
