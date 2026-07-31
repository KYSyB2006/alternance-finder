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


def construire() -> list[dict]:
    brutes = []
    for i, (intitule, description, lieu, rome, contrat, entreprise) in enumerate(OFFRES):
        brutes.append(
            {
                "id": f"DEMO{i:03d}",
                "intitule": intitule,
                "description": f"<p>{description}</p>",
                "dateCreation": f"2026-07-{(i % 28) + 1:02d}T09:00:00.000Z",
                "romeCode": rome,
                "typeContrat": contrat,
                "entreprise": {"nom": entreprise},
                "lieuTravail": {"libelle": lieu, "codePostal": lieu.split(" - ")[0] + "000"},
            }
        )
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

        offres, doublons = dedupliquer([depuis_reponse_api(b) for b in construire()])
        resultat = depot.enregistrer(offres)

        print(f"\n  Offres proposees   : {len(OFFRES)}")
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
