#!/usr/bin/env python3
"""Vérifie la configuration et prépare la base.

Diagnostique dans l'ordre où les problèmes se produisent réellement, et
s'arrête au premier en expliquant quoi faire. Un message d'erreur brut de
PostgreSQL — « fe_sendauth: no password supplied » — ne dit pas à quelqu'un qui
découvre l'outil qu'il lui manque un fichier `.env`.

    python scripts/initialiser.py           # diagnostic seul
    python scripts/initialiser.py --creer   # crée la base et applique les migrations
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE / "src"))

from config import charger_env  # noqa: E402
from stockage_vectoriel import pgvector_utilisable  # noqa: E402

VERT, ROUGE, JAUNE, FIN = "\033[92m", "\033[91m", "\033[93m", "\033[0m"
OK, KO, ATTENTION = f"{VERT}OK{FIN}", f"{ROUGE}ECHEC{FIN}", f"{JAUNE}A FAIRE{FIN}"


def etape(numero: int, libelle: str) -> None:
    print(f"\n{numero}. {libelle}")


def echec(message: str, remede: str) -> int:
    print(f"   {KO}  {message}")
    print(f"\n   {JAUNE}Que faire :{FIN}\n   {remede}\n")
    return 1


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--creer", action="store_true", help="cree la base et applique les migrations"
    )
    args = parser.parse_args()

    print("Diagnostic de l'installation\n" + "=" * 44)

    # ── 1. Fichier de configuration ──────────────────────────────────────────
    etape(1, "Configuration")
    chemin_env = RACINE / ".env"
    depuis_fichier = charger_env(chemin_env)

    # Le .env est le mode d'emploi normal, mais pas le seul : l'integration
    # continue et `scripts/base_ephemere.py` fournissent la configuration
    # directement par variables d'environnement, et n'ont aucun fichier a
    # deposer. Exiger le fichier rendait le script inutilisable dans ces deux
    # contextes — c'est-a-dire precisement la ou il doit tourner sans personne
    # pour lire le message d'erreur.
    depuis_environnement = bool(os.environ.get("PGDATABASE") or os.environ.get("PGHOST"))

    if depuis_fichier:
        print(f"   {OK}  .env trouve")
    elif depuis_environnement:
        print(f"   {OK}  fournie par l'environnement (pas de .env)")
    else:
        return echec(
            ".env introuvable et aucune variable PG* definie",
            "copier .env.example vers .env :\n"
            "     Copy-Item .env.example .env      (PowerShell)\n"
            "     cp .env.example .env             (bash)\n"
            "   puis y renseigner PGPASSWORD.",
        )

    motdepasse = os.environ.get("PGPASSWORD", "")
    if motdepasse.startswith("REMPLACE"):
        return echec(
            "PGPASSWORD n'a pas ete renseigne",
            "ouvrir .env et remplacer la valeur d'exemple par le mot de passe\n"
            "   choisi lors de l'installation de PostgreSQL.\n"
            "   Ecrire la valeur sans guillemets :  PGPASSWORD=monsecret\n"
            "   Mot de passe oublie ? Il se reinitialise depuis pgAdmin.",
        )
    if not motdepasse:
        # Un mot de passe vide est legitime : connexion par socket local, ou
        # methode « trust ». On le signale sans bloquer, car l'etape 3 sait
        # deja distinguer un refus d'authentification d'un serveur injoignable
        # et donnera un message plus precis que ce qu'on pourrait deviner ici.
        print(f"   {ATTENTION}  PGPASSWORD vide — correct seulement sans authentification")
    else:
        print(f"   {OK}  PGPASSWORD renseigne")

    # ── 2. Pilote ────────────────────────────────────────────────────────────
    etape(2, "Pilote psycopg")
    try:
        import psycopg
    except ImportError:
        return echec("psycopg absent", "pip install -r requirements.txt")
    print(f"   {OK}  psycopg {psycopg.__version__}")

    # ── 3. Serveur ───────────────────────────────────────────────────────────
    etape(3, "Serveur PostgreSQL")
    hote = os.environ.get("PGHOST", "localhost")
    port = os.environ.get("PGPORT", "5432")
    base = os.environ.get("PGDATABASE", "alternance")
    utilisateur = os.environ.get("PGUSER", "postgres")

    # Un serveur qui vient de demarrer ouvre son port avant d'accepter les
    # connexions : pendant l'initialisation du cluster, il ferme celles qui se
    # presentent. Sans reessai, le diagnostic echouerait alors que patienter
    # quelques secondes aurait suffi — le cas typique du premier
    # « docker compose up ».
    admin = None
    derniere = None
    for tentative in range(1, 16):
        try:
            admin = psycopg.connect(
                dbname="postgres",
                host=hote,
                port=port,
                user=utilisateur,
                password=motdepasse,
                autocommit=True,
                connect_timeout=3,
            )
            break
        except psycopg.OperationalError as erreur:
            derniere = erreur
            texte = str(erreur)
            # Mot de passe refuse : inutile d'insister, le serveur repond.
            if "password" in texte or "authentification" in texte or "authentication" in texte:
                return echec(
                    "mot de passe refuse",
                    "verifier PGPASSWORD dans .env.\n"
                    "   Pour le conteneur Docker, la valeur attendue est : alternance",
                )
            if tentative == 1:
                print(
                    f"   {JAUNE}...{FIN}  serveur pas encore pret, patience "
                    f"(jusqu'a 30 s au premier demarrage)",
                    flush=True,
                )
            time.sleep(2)

    if admin is None:
        texte = str(derniere)
        if "closed the connection" in texte or "server closed" in texte:
            return echec(
                f"le serveur {hote}:{port} refuse encore les connexions",
                "un serveur ecoute mais n'a pas fini de s'initialiser.\n"
                "   Verifier son etat :   docker compose ps\n"
                "   Suivre le demarrage : docker compose logs -f base\n"
                "   Attendre la ligne « database system is ready to accept connections ».",
            )
        return echec(
            f"serveur injoignable sur {hote}:{port}",
            "demarrer le conteneur :   docker compose up -d\n"
            "   puis verifier :           docker compose ps\n"
            "\n"
            "   Si tu utilises un PostgreSQL local plutot que Docker,\n"
            "   corriger PGPORT dans .env (5432 au lieu de 5433).",
        )
    print(f"   {OK}  joignable sur {hote}:{port}")

    with admin:
        # ── 4. Base de donnees ───────────────────────────────────────────────
        etape(4, f"Base « {base} »")
        existe = admin.execute("SELECT 1 FROM pg_database WHERE datname = %s", (base,)).fetchone()
        if not existe:
            if not args.creer:
                print(f"   {ATTENTION}  absente")
                print(f"\n   Relancer avec {JAUNE}--creer{FIN} pour la creer automatiquement.\n")
                return 1
            admin.execute(f'CREATE DATABASE "{base}"')
            print(f"   {OK}  creee")
        else:
            print(f"   {OK}  existe")

    # ── 5. Extension et migrations ───────────────────────────────────────────
    with psycopg.connect(
        dbname=base, host=hote, port=port, user=utilisateur, password=motdepasse, autocommit=True
    ) as connexion:
        etape(5, "Extension pgvector")
        # On tente l'installation au lieu de consulter la liste des extensions
        # disponibles : cette liste dit ce que le serveur possede, pas ce que
        # l'utilisateur a le droit d'installer. La distinction compte des que
        # le compte n'est pas superutilisateur — cas normal sur une base
        # hebergee — ou l'extension apparait disponible et sa creation echoue.
        pgvector = pgvector_utilisable(connexion)
        if pgvector:
            print(f"   {OK}  installee — recherche vectorielle indexee")
        else:
            # Indisponible n'est plus bloquant : le repli tableau prend le
            # relais. On le signale clairement, car la difference se voit sur
            # les temps de reponse une fois le corpus etoffe.
            print(f"   {ATTENTION}  indisponible sur {hote}:{port} — repli sans index")
            print("      Extension absente, ou compte sans droit de l'installer.")
            print("      Les vecteurs seront stockes en tableau natif et la")
            print("      similarite calculee sans index. Correct jusqu'a quelques")
            print("      milliers d'offres. Pour l'index HNSW :  docker compose up -d")

        etape(6, "Migrations")
        dossier = RACINE / "db" / "migrations"
        # Les variantes 003a et 003b sont exclusives : on retient celle qui
        # correspond a ce que le serveur sait faire, pas les deux.
        variante = "003a_vecteurs_pgvector.sql" if pgvector else "003b_vecteurs_tableau.sql"
        migrations = [
            m
            for m in sorted(dossier.glob("*.sql"))
            if not m.name.startswith("003") or m.name == variante
        ]
        if not migrations:
            return echec("aucun fichier de migration trouve", "verifier le dossier db/migrations/")

        tables_avant = _tables(connexion)
        if not args.creer and not tables_avant:
            print(f"   {ATTENTION}  schema absent")
            print(f"\n   Relancer avec {JAUNE}--creer{FIN} pour appliquer les migrations.\n")
            return 1

        if args.creer:
            for migration in migrations:
                connexion.execute(migration.read_text(encoding="utf-8"))
                print(f"   {OK}  {migration.name}")
        else:
            print(f"   {OK}  {len(tables_avant)} table(s) presente(s)")

        # ── 7. Etat du corpus ────────────────────────────────────────────────
        etape(7, "Corpus")
        total = connexion.execute("SELECT COUNT(*) FROM offre").fetchone()[0]
        sans_vecteur = connexion.execute(
            "SELECT COUNT(*) FROM offre WHERE vecteur IS NULL"
        ).fetchone()[0]
        print(f"   {OK}  {total} offre(s), dont {sans_vecteur} sans vecteur")

    print("\n" + "=" * 44)
    if total == 0:
        print(f"{VERT}Installation prete.{FIN} Prochaine etape : collecter des offres.\n")
        print('  python scripts/collecter.py --mots-cles "alternance data" \\')
        print("         --publiee-depuis 31 --max 300 --enregistrer\n")
        print("  (necessite FT_CLIENT_ID et FT_CLIENT_SECRET dans .env)")
    elif sans_vecteur:
        print(f"{VERT}Corpus present.{FIN} Il reste {sans_vecteur} offre(s) a encoder :\n")
        print("  python scripts/indexer.py")
    else:
        print(f"{VERT}Tout est pret.{FIN}\n")
        print("  python scripts/rechercher.py")
    return 0


def _tables(connexion) -> list[str]:
    return [
        ligne[0]
        for ligne in connexion.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
        ).fetchall()
    ]


if __name__ == "__main__":
    sys.exit(main())
