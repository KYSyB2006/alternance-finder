#!/usr/bin/env python3
"""Insère un corpus de démonstration, sans passer par l'API.

Permet d'éprouver la chaîne complète — déduplication, encodage, recherche,
filtres — avant d'avoir obtenu les identifiants France Travail.

    python scripts/corpus_demo.py            # insere et encode
    python scripts/corpus_demo.py --vider    # repart d'une base propre

Les offres sont fictives mais construites pour être représentatives : mêmes
formulations d'intitulés, mêmes variantes orthographiques, mêmes republications
qu'un corpus réel. Elles contiennent notamment des paires quasi identiques,
pour que la déduplication ait quelque chose à faire, et des postes hors sujet,
pour que le classement ait à trancher.

À ne pas confondre avec un corpus réel : les mesures du jalon J13 doivent
porter sur de vraies offres. Ce jeu sert à valider la mécanique, pas la
pertinence.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE / "src"))

from collecte.depot import DepotOffres  # noqa: E402
from collecte.normalisation import dedupliquer, depuis_reponse_api  # noqa: E402
from config import charger_env, parametres_pg  # noqa: E402

# (intitule, description, lieu, rome, contrat, entreprise)
#
# L'entreprise est fixée explicitement plutôt que générée : l'empreinte de
# déduplication porte sur (intitulé, entreprise, commune), donc deux
# republications de la même offre ne convergent que si ce champ coïncide. Le
# laisser varier au hasard masquerait la démonstration de la déduplication.
OFFRES = [
    # ── Cœur de cible : data en alternance ────────────────────────────────
    (
        "Alternance - Data Analyst (H/F)",
        "Dans le cadre d'un contrat d'apprentissage de 24 mois, vous participerez a "
        "l'analyse des donnees commerciales. Maitrise de SQL et Power BI attendue. "
        "Profil Bac+3 en informatique ou statistiques.",
        "90 - BELFORT",
        "M1403",
        "CDD",
        "Groupe Alpha",
    ),
    # Republication de l'offre precedente : casse et description differentes,
    # mais meme intitule normalise, meme entreprise, meme commune. Doit etre
    # dedupliquee — c'est le cas le plus frequent sur un corpus reel.
    (
        "ALTERNANCE DATA ANALYST H/F",
        "Contrat d'apprentissage 24 mois. Analyse de donnees commerciales, SQL, Power BI. Bac+3.",
        "90 - BELFORT",
        "M1403",
        "CDD",
        "Groupe Alpha",
    ),
    (
        "Alternant(e) Analyste decisionnel",
        "Contrat de professionnalisation. Conception de tableaux de bord decisionnels "
        "et reporting. Niveau Bac+5 exige, ecole d'ingenieur ou master.",
        "75 - PARIS 12",
        "M1403",
        "CDD",
        "Groupe Alpha",
    ),
    (
        "Alternance Charge d'etudes statistiques",
        "Apprentissage. Realisation d'etudes quantitatives, traitement de donnees "
        "d'enquete, restitution. BTS ou DUT accepte.",
        "25 - BESANCON",
        "M1403",
        "CDD",
        "Cabinet Beta",
    ),
    (
        "Alternance Developpeur Business Intelligence",
        "Contrat d'apprentissage. Developpement de rapports BI, modelisation de donnees. "
        "Bac+3 minimum. Presence 4 jours par semaine en entreprise.",
        "25 - BESANCON",
        "M1805",
        "CDD",
        "Institut Gamma",
    ),
    (
        "Alternance Ingenieur Data / Machine Learning",
        "Professionnalisation. Conception de modeles predictifs, Python, scikit-learn. "
        "Master ou equivalent Bac+5.",
        "69 - LYON 03",
        "M1805",
        "CDD",
        "Delta Solutions",
    ),
    (
        "Alternance Assistant(e) controle de gestion",
        "Apprentissage. Suivi budgetaire, tableaux de bord Excel, analyse d'ecarts. Bac+3.",
        "90 - BELFORT",
        "M1204",
        "CDD",
        "Epsilon Tech",
    ),
    # ── Proches semantiquement, vocabulaire different ─────────────────────
    (
        "Alternance Charge(e) d'etudes marketing",
        "Apprentissage. Analyse d'audience web, segmentation clients, restitution "
        "des indicateurs. Bac+3 en marketing ou statistiques.",
        "25 - BESANCON",
        "M1403",
        "CDD",
        "Zeta Industries",
    ),
    (
        "Alternance Assistant(e) qualite des donnees",
        "Contrat d'apprentissage. Fiabilisation des referentiels, detection d'anomalies, "
        "nettoyage de bases. Bac+2 accepte.",
        "90 - BELFORT",
        "M1805",
        "CDD",
        "Eta Conseil",
    ),
    # ── Data mais pas en alternance ───────────────────────────────────────
    (
        "Data Engineer confirme (H/F)",
        "CDI. Conception et maintenance de pipelines de donnees, ETL, Spark. "
        "Bac+5 avec 3 ans d'experience minimum.",
        "25 - BESANCON",
        "M1805",
        "CDI",
        None,
    ),
    (
        "Consultant Business Intelligence senior",
        "CDI. Accompagnement des clients sur leurs projets decisionnels. Bac+5, 5 ans d'experience.",
        "69 - LYON 06",
        "M1403",
        "CDI",
        "Theta Data",
    ),
    # ── Hors sujet, pour que le classement ait a trancher ─────────────────
    (
        "Alternance Boulanger-patissier",
        "Contrat d'apprentissage. Fabrication de pains, viennoiseries et patisseries. CAP vise.",
        "90 - BELFORT",
        "D1102",
        "CDD",
        "Iota Consulting",
    ),
    (
        "Alternance Mecanicien automobile",
        "Apprentissage. Entretien et reparation de vehicules legers. CAP ou Bac pro.",
        "25 - BESANCON",
        "I1604",
        "CDD",
        "Boulangerie Kappa",
    ),
    (
        "Plombier chauffagiste (H/F)",
        "CDI. Installation et maintenance sanitaire et chauffage. CAP exige.",
        "90 - BELFORT",
        "F1603",
        "CDI",
        "Garage Lambda",
    ),
    (
        "Alternance Assistant(e) ressources humaines",
        "Contrat de professionnalisation. Gestion administrative du personnel, recrutement. Bac+3.",
        "75 - PARIS 08",
        "M1502",
        "CDD",
        "Mu Services",
    ),
]


# ─────────────────────────────────────────────────────────────────────────────
# Volume généré, par-dessus le corpus écrit à la main.
#
# Les quinze offres ci-dessus portent les cas qui comptent : republications à
# dédupliquer, offres hors alternance, métiers sans rapport, champs manquants.
# Elles restent la partie pédagogique et ne sont jamais remplacées.
#
# Mais quinze offres ne suffisent pas à éprouver le reste. Une requête n'y
# remonte que trois résultats, l'agent de veille n'a rien à arbitrer, et le
# lot d'annotation est trop court pour que les métriques veuillent dire quoi
# que ce soit. D'où ce complément, dont le seul rôle est le volume.
#
# Il ne remplace pas des données réelles et ne prétend pas le faire : les
# formulations y sont recombinées, donc plus régulières que dans de vraies
# annonces. Un écart mesuré sur ce corpus ne dit rien de ce qu'on obtiendrait
# sur France Travail.
# ─────────────────────────────────────────────────────────────────────────────

_FAMILLES = [
    (
        "Data Analyst",
        "M1403",
        [
            "analyse des donnees commerciales",
            "construction de tableaux de bord",
            "fiabilisation des indicateurs de pilotage",
        ],
    ),
    (
        "Charge d'etudes statistiques",
        "M1403",
        ["etudes statistiques sectorielles", "traitement d'enquetes", "analyses de cohortes"],
    ),
    (
        "Developpeur Business Intelligence",
        "M1805",
        ["developpement de flux ETL", "modelisation d'entrepot de donnees"],
    ),
    (
        "Developpeur Python",
        "M1805",
        ["developpement d'applications metier", "automatisation de traitements"],
    ),
    (
        "Ingenieur Machine Learning",
        "M1805",
        ["mise en production de modeles", "industrialisation d'algorithmes"],
    ),
    (
        "Assistant qualite des donnees",
        "M1403",
        ["controle de coherence des referentiels", "detection d'anomalies"],
    ),
    ("Charge d'etudes marketing", "M1704", ["etudes de marche", "analyse du comportement client"]),
    ("Assistant controle de gestion", "M1204", ["suivi budgetaire", "elaboration du reporting"]),
    (
        "Technicien support informatique",
        "I1401",
        ["assistance aux utilisateurs", "maintenance du parc"],
    ),
    ("Chef de projet digital", "M1806", ["pilotage de projets web", "coordination des equipes"]),
]

_LIEUX = [
    ("90 - BELFORT", "90000"),
    ("25 - BESANCON", "25000"),
    ("25 - MONTBELIARD", "25200"),
    ("21 - DIJON", "21000"),
    ("70 - VESOUL", "70000"),
    ("68 - MULHOUSE", "68100"),
    ("69 - LYON 03", "69003"),
    ("75 - PARIS 12", "75012"),
    ("67 - STRASBOURG", "67000"),
]

_ENTREPRISES = [
    "Groupe Alpha",
    "Beta Solutions",
    "Gamma Industries",
    "Delta Conseil",
    "Epsilon Tech",
    "Zeta Industries",
    "Eta Numerique",
    "Theta Services",
    "Iota Data",
    "Kappa Groupe",
    "Lambda Systemes",
    "Mu Consulting",
    "Nu Digital",
    "Xi Analytics",
    "Omicron SA",
]

_RYTHMES = [
    ("contrat d'apprentissage de 24 mois", "Alternance"),
    ("contrat de professionnalisation de 12 mois", "Alternance"),
    ("contrat d'apprentissage de 12 mois", "Apprentissage"),
    ("contrat de professionnalisation de 24 mois", "Contrat pro"),
]


def generer(nombre: int, graine: int = 20260731) -> list[tuple]:
    """Complète le corpus jusqu'au volume demandé.

    Déterministe : une même graine produit le même corpus, sans quoi deux
    exécutions donneraient des mesures différentes sans que le code ait changé.

    Un tiers des offres omet volontairement le niveau requis, et un dixième la
    description entière. Ce n'est pas de la négligence : les annonces réelles
    sont souvent incomplètes, et c'est précisément ce qui doit déclencher
    l'abstention de l'agent de qualification. Un corpus trop propre le ferait
    paraître plus décidé qu'il ne le sera.
    """
    import random

    rng = random.Random(graine)
    offres = []
    for i in range(nombre):
        metier, rome, taches = _FAMILLES[i % len(_FAMILLES)]
        lieu, _ = _LIEUX[rng.randrange(len(_LIEUX))]
        entreprise = _ENTREPRISES[rng.randrange(len(_ENTREPRISES))]
        contrat_texte, prefixe = _RYTHMES[rng.randrange(len(_RYTHMES))]
        tache = taches[rng.randrange(len(taches))]

        intitule = f"{prefixe} {metier} (H/F)"
        # Distinguer les homonymes : sans cela, deux offres du meme metier chez
        # la meme entreprise dans la meme ville seraient dedupliquees, et le
        # volume demande ne serait jamais atteint.
        if i >= len(_FAMILLES):
            intitule = f"{prefixe} {metier} - ref {i:03d} (H/F)"

        if rng.random() < 0.10:
            description = None
        else:
            morceaux = [f"Dans le cadre d'un {contrat_texte}, vous participerez a {tache}."]
            if rng.random() > 0.33:
                morceaux.append(f"Profil Bac+{rng.choice([2, 3, 3, 5])} recherche.")
            morceaux.append("Rejoignez une equipe dynamique au sein d'une structure en croissance.")
            description = " ".join(morceaux)

        offres.append((intitule, description, lieu, rome, "CDD", entreprise))
    return offres


def construire(supplement: int = 0) -> list[dict]:
    brutes = []
    toutes = OFFRES + (generer(supplement) if supplement > 0 else [])
    for i, (intitule, description, lieu, rome, contrat, entreprise) in enumerate(toutes):
        brute = {
            "id": f"DEMO{i:03d}",
            "intitule": intitule,
            "description": f"<p>{description}</p>" if description else None,
            "dateCreation": f"2026-07-{(i % 28) + 1:02d}T09:00:00.000Z",
            "romeCode": rome,
            "typeContrat": contrat,
            "entreprise": {"nom": entreprise},
            "lieuTravail": {"libelle": lieu, "codePostal": lieu.split(" - ")[0] + "000"},
        }
        # Un quart des offres reste sans URL, deliberement : sur un corpus reel
        # (verifie le 2026-08-01, voir depuis_reponse_api) environ un quart des
        # offres n'a ni urlPostulation ni urlOrigine, et le bouton « Postuler »
        # doit s'absenter dans ce cas plutot que d'inventer un lien. Un corpus
        # de demo ou tout le monde a une URL masquerait ce chemin et laisserait
        # croire, a tort, que le bouton est toujours pose sur du vrai. `i % 4`
        # est deterministe : une meme position produit toujours le meme etat,
        # sans dependre d'une graine separee de `generer()`.
        if i % 4 != 3:
            brute["origineOffre"] = {"urlOrigine": f"https://example.com/offre/DEMO{i:03d}"}
        brutes.append(brute)
    return brutes


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--vider", action="store_true", help="supprime les offres existantes avant insertion"
    )
    parser.add_argument(
        "--sans-encodage", action="store_true", help="insere sans calculer les vecteurs"
    )
    parser.add_argument(
        "--volume",
        type=int,
        default=0,
        metavar="N",
        help="ajoute N offres generees au corpus ecrit a la main (defaut : 0)",
    )
    args = parser.parse_args()

    charger_env(RACINE / ".env")

    try:
        import psycopg
    except ImportError:
        print("psycopg absent : pip install -r requirements.txt", file=sys.stderr)
        return 1

    try:
        connexion = psycopg.connect(**parametres_pg(), autocommit=True)
    except Exception as erreur:
        print(
            f"Base injoignable : {str(erreur).splitlines()[0]}\n\n"
            "Lancer d'abord :  python scripts/initialiser.py --creer",
            file=sys.stderr,
        )
        return 1

    with connexion:
        depot = DepotOffres(connexion)

        if args.vider:
            with connexion.cursor() as curseur:
                curseur.execute("TRUNCATE offre RESTART IDENTITY CASCADE")
            print("Base videe.")

        offres, doublons = dedupliquer([depuis_reponse_api(b) for b in construire(args.volume)])
        resultat = depot.enregistrer(offres)

        print(f"\n  Offres proposees   : {len(OFFRES) + args.volume}")
        print(f"  Doublons intra-lot : {doublons}")
        print(f"  Inserees           : {resultat.inserees}")
        print(f"  Deja connues       : {resultat.ignorees}")
        print(f"  Corpus total       : {depot.compter()}")

        if args.sans_encodage:
            print("\n  Encodage ignore. Lancer scripts/indexer.py pour le faire.")
            return 0

        restant = depot.compter_sans_vecteur()
        if not restant:
            print("\n  Toutes les offres ont deja un vecteur.")
            return 0

        print(f"\n  Encodage de {restant} offre(s)...")
        encodeur = _encodeur(depot, connexion)
        if encodeur is None:
            return 1

        from indexation.indexeur import Indexeur

        bilan = Indexeur(depot, encodeur, taille_lot=64).indexer()
        print(f"  {bilan}")

    print("\n" + "=" * 52)
    print("Corpus pret. Essaie par exemple :\n")
    print('  python scripts/rechercher.py -q "analyse de donnees" --comparer')
    print('  python scripts/rechercher.py -q "analyse de donnees" \\')
    print("         --alternance --niveau-max 3 --departements 90,25")
    print("  python scripts/rechercher.py          # mode interactif")
    return 0


def _encodeur(depot, connexion):
    """Modèle neuronal si disponible, TF-IDF sinon."""
    try:
        import os

        import sentence_transformers  # noqa: F401

        from indexation.encodeur import EncodeurTransformers

        modele = os.environ.get("MODELE_ENCODAGE")
        encodeur = EncodeurTransformers(modele) if modele else EncodeurTransformers()
        print("  encodeur : neuronal")
        return encodeur
    except ImportError:
        pass

    try:
        from indexation.encodeur_tfidf import EncodeurTfidf
    except ImportError:
        print("  Aucun encodeur : pip install scikit-learn", file=sys.stderr)
        return None

    textes = [texte for _, texte in depot.sans_vecteur(limite=5000)]
    print(
        f"  encodeur : TF-IDF ajuste sur {len(textes)} textes (repli, sentence-transformers absent)"
    )
    return EncodeurTfidf(dimension=384).ajuster(textes)


if __name__ == "__main__":
    sys.exit(main())
