"""Chargement de la configuration locale.

Un seul chargeur pour tous les scripts : dupliquer cette fonction, comme c'était
le cas, garantit qu'une correction n'est appliquée qu'à un endroit sur trois.

Le traitement des guillemets mérite une note. Beaucoup d'éditeurs et
d'habitudes shell conduisent à écrire `PGPASSWORD="secret"` ou `PGPASSWORD=""`.
Sans déguillemetage, le mot de passe transmis serait littéralement `"secret"`
avec ses guillemets, ou `""` — deux caractères au lieu d'une chaîne vide. Le
message d'erreur de PostgreSQL serait alors « mot de passe incorrect », sans
aucun indice sur la cause réelle.
"""

from __future__ import annotations

import os
from pathlib import Path


def _deguillemeter(valeur: str) -> str:
    """Retire une paire de guillemets englobants, simples ou doubles."""
    valeur = valeur.strip()
    if len(valeur) >= 2 and valeur[0] == valeur[-1] and valeur[0] in ("'", '"'):
        return valeur[1:-1]
    return valeur


IGNORER = "ALTERNANCE_IGNORER_ENV"


def charger_env(chemin: Path | str, ecraser: bool = True) -> bool:
    """Charge un fichier .env dans l'environnement du processus.

    `ecraser=True` par défaut : le fichier fait autorité. C'est le comportement
    attendu quand on modifie `.env` puis relance — l'inverse laisserait une
    ancienne valeur de session masquer la correction, ce qui est déroutant.

    Ce même choix pose problème dès qu'un appelant veut piloter la connexion
    depuis l'extérieur : ses variables sont écrasées par le fichier, en silence.
    C'est le cas de `scripts/base_ephemere.py`, qui pointe les scripts vers une
    base temporaire — sans échappatoire, le `.env` de la machine reprenait la
    main et les scripts tentaient de joindre la base habituelle.

    D'où `ALTERNANCE_IGNORER_ENV=1`, qui neutralise entièrement le chargement.
    Une variable dédiée plutôt qu'un renversement de la priorité : inverser la
    règle par défaut ferait réapparaître le problème que `ecraser=True` résout.

    Renvoie False si le fichier n'existe pas — ou s'il a été délibérément
    ignoré — ce qui permet à l'appelant de distinguer « absent » de « présent
    mais incomplet ».
    """
    if os.environ.get(IGNORER, "").strip() not in ("", "0", "false", "False"):
        return False

    chemin = Path(chemin)
    if not chemin.exists():
        return False

    for ligne in chemin.read_text(encoding="utf-8").splitlines():
        ligne = ligne.strip()
        if not ligne or ligne.startswith("#") or "=" not in ligne:
            continue
        cle, _, valeur = ligne.partition("=")
        cle = cle.strip()
        valeur = _deguillemeter(valeur)
        if ecraser or cle not in os.environ:
            os.environ[cle] = valeur
    return True


def parametres_pg() -> dict[str, str | int]:
    """Paramètres de connexion, avec les valeurs par défaut usuelles.

    Les construire explicitement plutôt que de laisser psycopg lire les
    variables PG* permet de savoir précisément ce qui est envoyé — utile quand
    le diagnostic doit expliquer ce qui a échoué.
    """
    return {
        "host": os.environ.get("PGHOST", "localhost"),
        "port": int(os.environ.get("PGPORT", "5432")),
        "dbname": os.environ.get("PGDATABASE", "alternance"),
        "user": os.environ.get("PGUSER", "postgres"),
        "password": os.environ.get("PGPASSWORD", ""),
    }
