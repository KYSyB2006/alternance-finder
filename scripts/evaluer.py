#!/usr/bin/env python3
"""Compare les systèmes de recherche sur le jeu annoté, et rédige le rapport.

C'est l'étape qui répond à la question du projet : le sémantique fait-il mieux
que les mots-clés, et de combien.

    python scripts/evaluer.py                    # tableau a l'ecran
    python scripts/evaluer.py -k 5               # a une autre profondeur
    python scripts/evaluer.py --rapport          # ecrit docs/EVALUATION.md
    python scripts/evaluer.py --detail           # resultat requete par requete

Les requêtes évaluées sont celles qui ont été annotées sur `/annotation`. Une
requête dont aucune offre n'a été jugée pertinente est écartée : la compter à
zéro ferait baisser tous les systèmes également et ne mesurerait que
l'incomplétude de l'annotation.

Le rapport est écrit **y compris si les résultats sont défavorables à
l'approche sémantique**. Une comparaison dont on ne publierait que les issues
favorables ne mesure rien, et l'honnêteté de la démarche est ici plus
défendable qu'un gain affiché.
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE / "src"))

from config import charger_env, parametres_pg  # noqa: E402
from evaluation.annotation import PROFONDEUR_PAR_SYSTEME, DepotAnnotations  # noqa: E402
from evaluation.comparaison import avertissements, comparer, tableau_markdown  # noqa: E402
from recherche.filtres import Contraintes  # noqa: E402
from recherche.moteur import MoteurRecherche  # noqa: E402

GRAS, ATTENUE, JAUNE, FIN = "\033[1m", "\033[2m", "\033[93m", "\033[0m"


def _decrire(arguments) -> str:
    """Resume lisible des contraintes, consigne dans le rapport.

    Sans cette mention, deux rapports produits avec des filtres differents
    seraient indiscernables, et leurs chiffres compares a tort.
    """
    morceaux = []
    if arguments.alternance:
        morceaux.append("alternance uniquement")
    if arguments.niveau_max:
        morceaux.append(f"niveau ≤ bac+{arguments.niveau_max}")
    if arguments.departements:
        morceaux.append(f"départements {arguments.departements}")
    return " · ".join(morceaux) if morceaux else "aucune (S2 non évalué)"


def _construire_encodeur(connexion):
    """Réutilise la logique de `rechercher.py` plutôt que de la dupliquer.

    Une divergence entre les deux ferait évaluer un encodeur différent de celui
    qui sert réellement, et les chiffres publiés ne correspondraient plus à
    l'outil livré.
    """
    sys.path.insert(0, str(RACINE / "scripts"))
    from rechercher import construire_encodeur

    return construire_encodeur(connexion, verbeux=True)


DESCRIPTIONS = {
    "S0": "Recherche par mots-clés — la référence à battre",
    "S1": "Similarité sémantique seule",
    "S2": "Sémantique plus filtres symboliques",
}


def _ecrire_rapport(comparaison, chemin: Path, encodeur: str, contraintes_decrites: str) -> None:
    reference = comparaison.reference()
    mesures = [b.systeme for b in comparaison.bilans]

    reserves = avertissements(comparaison)

    lignes = [
        "# Évaluation des systèmes de recherche",
        "",
        f"Généré le {datetime.now():%d/%m/%Y} · encodeur `{encodeur}` · "
        f"profondeur k = {comparaison.k}",
        "",
    ]

    # L'avertissement passe AVANT les tableaux, pas apres.
    #
    # Cette place n'est pas cosmetique. Un rapport de ce projet a deja ete
    # versionne alors qu'il reposait sur des annotations de mise au point :
    # ses tableaux avaient toutes les apparences d'une mesure, et ses reserves
    # etaient plus bas, la ou l'on ne descend pas quand on a deja lu les
    # chiffres. Un lecteur retient ce qu'il voit en premier.
    if reserves:
        lignes += [
            "> **Ces chiffres ne sont pas publiables en l'état.**",
            "> ",
            *[f"> - {r}" for r in reserves],
            "> ",
            "> Les réserves détaillées figurent plus bas. Tant qu'elles subsistent, "
            "ce rapport documente le fonctionnement du dispositif, pas la qualité "
            "des systèmes.",
            "",
        ]

    # Ne lister que ce qui a reellement ete mesure. Annoncer trois systemes
    # dans un rapport qui n'en chiffre que deux laisse croire que le troisieme
    # a ete evalue et juge equivalent.
    lignes += [
        "## Ce qui est mesuré",
        "",
        f"{len(mesures)} système(s) sur les mêmes requêtes, confrontés aux mêmes "
        "jugements humains :",
        "",
        "| Système | Description |",
        "|---|---|",
        *[f"| {s} | {DESCRIPTIONS.get(s, '')} |" for s in mesures],
        "",
        f"Contraintes appliquées : {contraintes_decrites}.",
        "",
        "Les jugements viennent d'une annotation à l'aveugle : au moment de juger, "
        "la provenance des offres n'était pas connue, les résultats des systèmes "
        "ayant été fusionnés et mélangés côté serveur.",
        "",
        "## Résultats",
        "",
        tableau_markdown(comparaison),
        "",
        f"Sur {len(comparaison.requetes_evaluees)} requête(s) évaluée(s).",
        "",
    ]

    if reference is not None:
        ecarts = []
        for bilan in comparaison.bilans:
            if bilan.systeme == "S0":
                continue
            absolu = comparaison.ecart_absolu(bilan.systeme)
            relatif = comparaison.ecart_relatif(bilan.systeme)
            sens = "au-dessus" if (absolu or 0) >= 0 else "en dessous"
            if relatif is None:
                ecarts.append(
                    f"- **{bilan.systeme}** : {abs(absolu):+.3f} de précision par rapport "
                    f"à S0 ({reference.precision:.3f} → {bilan.precision:.3f}). "
                    "L'écart relatif n'est pas rapporté : la référence est trop basse "
                    "pour qu'un pourcentage veuille dire quelque chose."
                )
            else:
                ecarts.append(
                    f"- **{bilan.systeme}** : {abs(relatif):.0%} {sens} de S0 en précision "
                    f"({reference.precision:.3f} → {bilan.precision:.3f})."
                )
        if ecarts:
            lignes += ["### Écart à la référence", "", *ecarts, ""]

    if reserves:
        lignes += [
            "## Réserves",
            "",
            "Elles figurent ici et non en note de bas de page : une mesure fragile "
            "présentée sans réserve est plus trompeuse qu'une mesure absente, "
            "puisqu'elle a l'apparence d'un résultat.",
            "",
            *[f"- {r}" for r in reserves],
            "",
        ]

    lignes += [
        "## Comment lire la couverture",
        "",
        "Les offres non jugées comptent comme non pertinentes, faute de mieux — c'est la "
        "convention en recherche d'information. La colonne « couverture » indique la part "
        "des résultats effectivement jugés : basse, elle invalide la mesure plus sûrement "
        "qu'un mauvais score, car elle signale qu'on mesure surtout l'absence d'annotation.",
        "",
        "## Reproduire",
        "",
        "```bash",
        "python scripts/servir.py          # annoter sur /annotation",
        f"python scripts/evaluer.py -k {comparaison.k} --rapport",
        "```",
        "",
    ]

    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text("\n".join(lignes), encoding="utf-8")


def principal() -> int:
    analyseur = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    analyseur.add_argument("-k", type=int, default=10, help="profondeur d'evaluation")
    analyseur.add_argument(
        "--profondeur-annotation",
        type=int,
        default=PROFONDEUR_PAR_SYSTEME,
        help="profondeur utilisee lors de l'annotation (defaut : %(default)s)",
    )
    analyseur.add_argument("--rapport", action="store_true", help="ecrit docs/EVALUATION.md")
    analyseur.add_argument("--detail", action="store_true", help="resultat par requete")

    # Sans contrainte, S2 n'a rien a appliquer : le moteur ne le produit pas et
    # l'evaluation ne compare que S0 et S1. Ces options existent pour que S2
    # puisse etre mesure, plutot que d'etre annonce sans jamais l'etre.
    groupe = analyseur.add_argument_group("contraintes appliquees a S2")
    groupe.add_argument("--alternance", action="store_true", help="alternance uniquement")
    groupe.add_argument("--niveau-max", type=int, help="niveau maximum, en annees apres le bac")
    groupe.add_argument("--departements", help="codes separes par des virgules")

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

    with connexion:
        depot = DepotAnnotations(connexion)
        requetes = [ligne["requete"] for ligne in depot.requetes_annotees()]
        if not requetes:
            print("\nAucune requete annotee.\n")
            print("Lancer le service et annoter d'abord :")
            print("  python scripts/servir.py     puis  http://127.0.0.1:8000/annotation\n")
            return 1

        encodeur = _construire_encodeur(connexion)
        if encodeur is None:
            return 1

        contraintes = Contraintes(
            alternance_uniquement=arguments.alternance,
            niveau_maximum=arguments.niveau_max,
            departements=frozenset(
                d.strip() for d in arguments.departements.split(",") if d.strip()
            )
            if arguments.departements
            else None,
        )
        decrites = _decrire(arguments)

        moteur = MoteurRecherche(connexion, encodeur)
        try:
            resultat = comparer(
                moteur,
                depot,
                requetes,
                k=arguments.k,
                profondeur_annotation=arguments.profondeur_annotation,
                contraintes=contraintes if not contraintes.est_vide() else None,
            )
        except ValueError as erreur:
            print(f"\n{erreur}\n", file=sys.stderr)
            return 2

    print(f"\n{GRAS}Comparaison des systemes{FIN}  ·  k = {resultat.k}\n")
    print(tableau_markdown(resultat))
    print(f"\n{ATTENUE}{len(resultat.requetes_evaluees)} requete(s) evaluee(s){FIN}")

    for message in avertissements(resultat):
        print(f"{JAUNE}  ! {message}{FIN}")

    if arguments.detail:
        print(f"\n{GRAS}Detail par requete{FIN}")
        for bilan in resultat.bilans:
            print(f"\n  {bilan.systeme}")
            for mesure in bilan.detail:
                print(
                    f"    {mesure.requete[:38]:40} p={mesure.precision:.3f} "
                    f"ndcg={mesure.ndcg:.3f} non_jugees={mesure.non_jugees}"
                )

    if arguments.rapport:
        chemin = RACINE / "docs" / "EVALUATION.md"
        _ecrire_rapport(resultat, chemin, encodeur.nom, decrites)
        print(f"\nRapport ecrit : {chemin.relative_to(RACINE)}")

    return 0


if __name__ == "__main__":
    raise SystemExit(principal())
