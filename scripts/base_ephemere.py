#!/usr/bin/env python3
"""Lance une commande contre une base PostgreSQL temporaire et jetable.

À quoi cela sert
----------------
Les tests d'intégration ont besoin d'un vrai serveur PostgreSQL : une connexion
simulée accepte n'importe quel SQL, y compris invalide, et ne peut donc pas
détecter qu'une requête est fausse. C'est ce qui avait laissé passer une
migration de repli inutilisable.

Mais exiger une base installée pour lancer les tests revient, en pratique, à ne
plus les lancer du tout — et la CI devient alors le seul endroit où ils tournent,
c'est-à-dire l'endroit où l'on découvre les défauts le plus tard.

Ce script supprime cette condition : il démarre un serveur PostgreSQL complet
dans un dossier temporaire, exécute ce qu'on lui demande, puis efface tout.

Ce que ce script n'est pas
--------------------------
Ce n'est pas la base du projet. La base du projet reste celle de `compose.yml`,
lancée par Docker, avec ses données persistantes. Le serveur créé ici vit le
temps d'une commande et disparaît : il ne sert qu'à vérifier que le code parle
correctement à un vrai PostgreSQL.

Installation
------------
    pip install pgserver

`pgserver` embarque les binaires PostgreSQL et l'extension pgvector. Il ne
demande ni droits administrateur, ni service système, ni port réseau — la
connexion passe par un socket local.

Usage
-----
    python scripts/base_ephemere.py -- pytest -m integration
    python scripts/base_ephemere.py --sans-pgvector -- pytest -m integration
    python scripts/base_ephemere.py -- python scripts/initialiser.py --creer

L'option `--sans-pgvector` est celle qui a le plus de valeur : elle reproduit
localement une base dépourvue de l'extension, donc le chemin de repli. C'est
exactement la configuration dans laquelle le défaut passé était invisible.
"""

from __future__ import annotations

import argparse
import contextlib
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE / "src"))


def _exiger_pgserver():
    try:
        import pgserver
    except ImportError:
        print(
            "pgserver n'est pas installe.\n\n"
            "  pip install pgserver\n\n"
            "Ce paquet embarque PostgreSQL et pgvector, sans droits\n"
            "administrateur ni service systeme. Il ne sert qu'aux tests :\n"
            "la base du projet reste celle de compose.yml.",
            file=sys.stderr,
        )
        raise SystemExit(2) from None
    return pgserver


ROLE_RESTREINT = "sans_extension"


def _creer_role_sans_extension(connexion) -> str:
    """Cree un role incapable d'installer une extension, et le renvoie.

    Supprimer l'extension ne suffirait pas : la migration la recreerait aussitot
    et le chemin de repli ne serait jamais emprunte. Le test passerait au vert
    en ayant mesure autre chose que ce qu'il annonce.

    Ce qui rend pgvector reellement indisponible, c'est le droit : seul un
    superutilisateur peut installer une extension. On cree donc un role ordinaire
    — droit de creer tables et index, pas d'extensions — et on s'y connecte.
    PostgreSQL refuse alors le CREATE EXTENSION exactement comme le ferait un
    serveur ou l'extension n'est pas fournie, ce qui est le cas d'une base
    hebergee sur laquelle on n'est pas administrateur.
    """
    with connexion.cursor() as curseur:
        curseur.execute(f"DROP ROLE IF EXISTS {ROLE_RESTREINT}")
        curseur.execute(f"CREATE ROLE {ROLE_RESTREINT} LOGIN")
        curseur.execute(f"GRANT ALL ON SCHEMA public TO {ROLE_RESTREINT}")
        curseur.execute(f"GRANT ALL ON DATABASE postgres TO {ROLE_RESTREINT}")
    return ROLE_RESTREINT


def principal() -> int:
    analyseur = argparse.ArgumentParser(
        description="Execute une commande contre une base PostgreSQL jetable.",
        epilog="Tout ce qui suit -- est transmis tel quel a la commande.",
    )
    analyseur.add_argument(
        "--sans-pgvector",
        action="store_true",
        help="empeche l'installation de l'extension, pour exercer le repli tableau",
    )
    analyseur.add_argument(
        "--garder",
        action="store_true",
        help="conserve le dossier de la base apres coup, pour inspection",
    )
    analyseur.add_argument("commande", nargs=argparse.REMAINDER)
    arguments = analyseur.parse_args()

    commande = [a for a in arguments.commande if a != "--"]
    if not commande:
        analyseur.error("aucune commande fournie (exemple : -- pytest -m integration)")

    pgserver = _exiger_pgserver()
    import psycopg

    dossier = Path(tempfile.mkdtemp(prefix="alternance-base-"))
    print(f"base temporaire : {dossier}", file=sys.stderr)

    try:
        serveur = pgserver.get_server(dossier, cleanup_mode=None)

        with psycopg.connect(
            host=str(dossier), dbname="postgres", user="postgres", autocommit=True
        ) as connexion:
            if arguments.sans_pgvector:
                utilisateur = _creer_role_sans_extension(connexion)
                mode = "sans pgvector — exerce le repli tableau"
            else:
                connexion.execute("CREATE EXTENSION IF NOT EXISTS vector")
                utilisateur = "postgres"
                mode = "avec pgvector — exerce le dialecte natif"

        environnement = {
            **os.environ,
            # Sans cela, les scripts rechargeraient le .env de la machine, qui
            # fait autorite par defaut, et iraient interroger la base habituelle
            # en ignorant celle qu'on vient de creer — l'echec serait attribue
            # au code alors qu'il viendrait de la configuration.
            "ALTERNANCE_IGNORER_ENV": "1",
            "PGHOST": str(dossier),
            "PGDATABASE": "postgres",
            "PGUSER": utilisateur,
            "PGPASSWORD": "",
            "PGPORT": "5432",
            # Le socket rend le port sans objet, mais certains scripts lisent
            # PGPORT sans condition : mieux vaut une valeur coherente qu'une
            # absence qui provoquerait une erreur loin d'ici.
        }

        print(f"mode     : {mode}", file=sys.stderr)
        print(f"commande : {' '.join(commande)}\n", file=sys.stderr)

        return subprocess.call(commande, cwd=RACINE, env=environnement)

    finally:
        # L'arret du serveur ne doit jamais masquer le resultat de la commande :
        # un echec de nettoyage n'apprend rien sur le code teste.
        with contextlib.suppress(Exception):
            serveur.cleanup()
        if arguments.garder:
            print(f"\nbase conservee : {dossier}", file=sys.stderr)
        else:
            shutil.rmtree(dossier, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(principal())
