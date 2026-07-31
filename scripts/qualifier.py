#!/usr/bin/env python3
"""Qualifie les offres et mesure l'agent face aux annotations humaines.

    python scripts/qualifier.py                    # qualifie ce qui ne l'est pas
    python scripts/qualifier.py --rejuger          # rejuge tout, apres un changement
    python scripts/qualifier.py --mesurer          # accord et abstention
    python scripts/qualifier.py --comparer         # plusieurs reglages cote a cote

Le verdict a trois issues : `retenue`, `ecartee`, `a_revoir`. La troisième
n'est pas un échec — c'est l'abstention explicite, et c'est elle qui rend les
deux autres exploitables.

La mesure rapporte **deux chiffres séparés** : l'accord sur les cas tranchés et
le taux d'abstention. Les fusionner effacerait l'arbitrage qui compte.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE / "src"))

from agents.qualification import (  # noqa: E402
    DepotQualifications,
    JugeRegles,
    Profil,
    Verdict,
    qualifier_lot,
)
from config import charger_env, parametres_pg  # noqa: E402
from evaluation.annotation import DepotAnnotations  # noqa: E402
from evaluation.qualite_agent import avertissements, comparer_juges, mesurer  # noqa: E402
from recherche.filtres import Rythme  # noqa: E402

GRAS, ATTENUE, JAUNE, VERT, FIN = "\033[1m", "\033[2m", "\033[93m", "\033[92m", "\033[0m"


def _profil(arguments) -> Profil:
    return Profil(
        niveau_actuel=arguments.niveau,
        departements=frozenset(
            d.strip() for d in (arguments.departements or "").split(",") if d.strip()
        ),
        rythme_souhaite=Rythme(arguments.rythme) if arguments.rythme else None,
    )


def _toutes_les_offres(connexion, limite: int) -> list[dict]:
    with connexion.cursor() as curseur:
        curseur.execute(
            "SELECT id, intitule, description, commune FROM offre ORDER BY id LIMIT %s", (limite,)
        )
        return [
            {"id": i, "intitule": t, "description": d, "commune": c}
            for i, t, d, c in curseur.fetchall()
        ]


def _afficher_bilan(bilan) -> None:
    print(f"\n{GRAS}Mesure face aux annotations{FIN}  ·  juge {bilan.modele}\n")
    print(f"  accord           {bilan.accord:>7.1%}   sur {bilan.tranches} cas tranches")
    print(f"  abstention       {bilan.abstention:>7.1%}   ({bilan.abstenues}/{bilan.total})")
    print(f"  retenues a tort  {bilan.faux_retenus:>7}")
    print(f"  ecartees a tort  {bilan.faux_ecartes:>7}   (l'erreur la plus couteuse)")

    for message in avertissements(bilan):
        print(f"{JAUNE}  ! {message}{FIN}")


def principal() -> int:
    analyseur = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    analyseur.add_argument("--niveau", type=int, default=3, help="niveau actuel, apres le bac")
    analyseur.add_argument("--departements", help="codes separes par des virgules")
    analyseur.add_argument("--rythme", choices=["apprentissage", "professionnalisation"])
    analyseur.add_argument(
        "--tolerance",
        type=int,
        default=1,
        help="informations manquantes tolerees avant abstention (defaut : %(default)s)",
    )
    analyseur.add_argument("--rejuger", action="store_true", help="rejuge meme le deja juge")
    analyseur.add_argument("--mesurer", action="store_true", help="confronte aux annotations")
    analyseur.add_argument(
        "--comparer", action="store_true", help="mesure plusieurs tolerances cote a cote"
    )
    analyseur.add_argument("--max", type=int, default=1000)
    arguments = analyseur.parse_args()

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

    profil = _profil(arguments)

    with connexion:
        depot = DepotQualifications(connexion)
        annotations_depot = DepotAnnotations(connexion)

        # ── Comparaison de reglages ──────────────────────────────────────────
        if arguments.comparer:
            annotations = {
                ligne["requete"]: annotations_depot.jugements(ligne["requete"])
                for ligne in annotations_depot.requetes_annotees()
            }
            if not annotations:
                print("\nAucune annotation : rien a quoi comparer.\n")
                print("Annoter d'abord :  python scripts/servir.py  puis  /annotation\n")
                return 1

            offres = _toutes_les_offres(connexion, arguments.max)
            bilans = []
            for tolerance in (0, 1, 2, 3):
                juge = JugeRegles(tolerance_incertitude=tolerance)
                quals = qualifier_lot(juge, offres, profil)
                bilans.append(mesurer(quals, annotations, modele=juge.nom))

            print(f"\n{GRAS}Effet de la tolerance a l'incertitude{FIN}\n")
            print(comparer_juges(bilans))
            print(
                f"\n{ATTENUE}Un juge n'est meilleur que si les deux colonnes s'ameliorent :{FIN}"
                f"\n{ATTENUE}gagner en accord en s'abstenant davantage deplace le travail,{FIN}"
                f"\n{ATTENUE}il ne le supprime pas.{FIN}\n"
            )
            return 0

        # ── Qualification ────────────────────────────────────────────────────
        if not arguments.mesurer:
            offres = (
                _toutes_les_offres(connexion, arguments.max)
                if arguments.rejuger
                else depot.offres_a_qualifier(arguments.max)
            )
            if not offres:
                print("\nToutes les offres sont deja qualifiees.")
                print("Pour rejuger apres un changement de profil :  --rejuger\n")
            else:
                juge = JugeRegles(tolerance_incertitude=arguments.tolerance)
                print(
                    f"\n{GRAS}Qualification{FIN}  ·  {len(offres)} offre(s)  ·  juge {juge.nom}\n"
                )
                for qualification in qualifier_lot(juge, offres, profil):
                    depot.enregistrer(qualification)

            repartition = depot.repartition()
            total = sum(repartition.values()) or 1
            for verdict in Verdict:
                nombre = repartition.get(verdict.value, 0)
                print(f"  {verdict.value:<10} {nombre:>5}   {nombre / total:>6.1%}")
            print(
                f"\n{ATTENUE}  « a_revoir » n'est pas un echec : c'est l'abstention,{FIN}"
                f"\n{ATTENUE}  et c'est elle qui rend les deux autres verdicts fiables.{FIN}"
            )

        # ── Mesure ───────────────────────────────────────────────────────────
        if arguments.mesurer or not arguments.rejuger:
            annotations = {
                ligne["requete"]: annotations_depot.jugements(ligne["requete"])
                for ligne in annotations_depot.requetes_annotees()
            }
            if not annotations:
                if arguments.mesurer:
                    print("\nAucune annotation : rien a quoi comparer.\n")
                    print("Annoter d'abord :  python scripts/servir.py  puis  /annotation\n")
                    return 1
                return 0

            verdicts = depot.verdicts()
            offres = _toutes_les_offres(connexion, arguments.max)
            juge = JugeRegles(tolerance_incertitude=arguments.tolerance)
            quals = [q for q in qualifier_lot(juge, offres, profil) if q.offre_id in verdicts]
            _afficher_bilan(mesurer(quals, annotations, modele=juge.nom))
            print()

    return 0


if __name__ == "__main__":
    raise SystemExit(principal())
