#!/usr/bin/env python3
"""Pose une question sur les offres, réponse rédigée avec ses sources (RAG).

    python scripts/questionner.py "Quelles offres demandent du SQL ?"
    python scripts/questionner.py "Quelles offres demandent du SQL ?" --voir-prompt

    python scripts/questionner.py "Résume ces offres" --contient SQL

`--contient` cherche un mot dans toute la base, au lieu des offres les plus
proches : à utiliser dès qu'on veut toutes les offres. La recherche porte sur le
mot exact, donc « SQL » ne trouve pas « PostgreSQL ».

`--voir-prompt` affiche ce que le modèle recevrait, sans l'appeler : utile pour
savoir si une mauvaise réponse vient de la recherche ou du modèle.

Modèle : installer Ollama (https://ollama.com), puis `ollama pull gemma3:4b`.
Variables facultatives du .env : OLLAMA_MODELE, OLLAMA_URL.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE / "src"))
sys.path.insert(0, str(RACINE / "scripts"))

from rechercher import _expliquer_echec_connexion, construire_encodeur  # noqa: E402

from collecte.normalisation import nettoyer_html  # noqa: E402
from config import charger_env, parametres_pg  # noqa: E402
from generation.llm import ClientOllama, ModeleIndisponible  # noqa: E402
from generation.rag import AssistantRAG, construire_messages  # noqa: E402
from recherche.moteur import MoteurRecherche  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("question")
    parser.add_argument("-k", type=int, default=5, help="nombre d'offres données au modèle")
    parser.add_argument("--contient", metavar="MOT", help="toutes les offres contenant ce mot")
    parser.add_argument("--voir-prompt", action="store_true", dest="voir_prompt")
    args = parser.parse_args()
    if args.contient and args.voir_prompt:
        parser.error("--voir-prompt ne s'utilise pas avec --contient")
    charger_env(RACINE / ".env")

    import psycopg

    try:
        connexion = psycopg.connect(**parametres_pg(), autocommit=True)
    except psycopg.Error as erreur:
        _expliquer_echec_connexion(erreur)
        return 1

    with connexion:
        encodeur = construire_encodeur(connexion)
        if encodeur is None:
            return 1
        modele = ClientOllama(
            modele=os.environ.get("OLLAMA_MODELE") or "gemma3:4b",
            url=os.environ.get("OLLAMA_URL") or "http://localhost:11434",
        )
        assistant = AssistantRAG(MoteurRecherche(connexion, encodeur), modele, args.k)

        if args.voir_prompt:
            for message in construire_messages(args.question, assistant.recuperer(args.question)):
                print(f"\n--- {message['role']} ---\n{message['content']}")
            return 0

        try:
            if args.contient:
                reponse = assistant.repondre_contenant(args.question, args.contient)
            else:
                reponse = assistant.repondre(args.question)
        except ModeleIndisponible as erreur:
            print(erreur, file=sys.stderr)
            return 1

    print(f"\n{reponse.texte}\n")
    for s in reponse.sources:
        if s.numero in reponse.citees:
            print(f"  [{s.numero}] {s.intitule} · {s.entreprise or '?'} {s.url or ''}")
    if args.contient:
        print(f"\n{len(reponse.trouvees)} offre(s) contiennent « {args.contient} » :")
        for r in reponse.trouvees:
            print(f"  - {nettoyer_html(r.intitule)} · {r.entreprise or '?'} {r.url or ''}")
        if len(reponse.trouvees) > len(reponse.sources):
            print(f"Le modèle en a lu {len(reponse.sources)}, sans les annonces en double.")
    if not reponse.fiable:
        print("\nAttention : source inventée ou absente, réponse à vérifier.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
