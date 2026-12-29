"""Tests contre une vraie base PostgreSQL.

Ces tests couvrent ce que les connexions simulées ne peuvent pas voir : un faux
mock accepte n'importe quel SQL, y compris invalide. C'est précisément par là
qu'un défaut était passé — le repli sans pgvector proposait un chemin que le
code ne savait pas exécuter, et aucun test unitaire ne pouvait le détecter.

Ils s'ignorent proprement sans base accessible, pour ne pas bloquer un
développement hors ligne :

    PGDATABASE=alternance pytest -m integration

En intégration continue, deux services sont fournis — l'un avec pgvector,
l'autre sans — de sorte que les deux dialectes soient exercés à chaque commit.
"""

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from collecte.depot import DepotOffres  # noqa: E402
from collecte.normalisation import Offre, dedupliquer, depuis_reponse_api  # noqa: E402
from generation.rag import AssistantRAG  # noqa: E402
from indexation.encodeur import EncodeurDeterministe  # noqa: E402
from indexation.indexeur import Indexeur  # noqa: E402
from recherche.filtres import Contraintes  # noqa: E402
from recherche.moteur import MoteurRecherche  # noqa: E402
from stockage_vectoriel import ModeVectoriel, detecter, pgvector_utilisable  # noqa: E402

pytestmark = pytest.mark.integration

RACINE = Path(__file__).resolve().parents[1]
MIGRATIONS = RACINE / "db" / "migrations"


@pytest.fixture(scope="module")
def connexion():
    """Connexion à la base de test, ou saut du module entier."""
    if not os.environ.get("PGDATABASE"):
        pytest.skip("PGDATABASE non defini : tests d'integration ignores")
    psycopg = pytest.importorskip("psycopg")

    from config import parametres_pg

    try:
        cnx = psycopg.connect(**parametres_pg(), autocommit=True, connect_timeout=5)
    except Exception as erreur:  # pragma: no cover
        pytest.skip(f"base injoignable : {str(erreur).splitlines()[0]}")

    with cnx:
        yield cnx


@pytest.fixture
def base_vierge(connexion):
    """Applique le schéma depuis zéro, en choisissant la variante disponible.

    Repartir d'une base propre à chaque test évite qu'un test dépende du
    précédent — dépendance qui ne se voit qu'en cas d'exécution partielle.
    """
    with connexion.cursor() as curseur:
        curseur.execute(
            "DROP TABLE IF EXISTS qualification, annotation, essai_collecte, offre CASCADE"
        )

    # Même critère qu'en production : ce qui compte n'est pas que le serveur
    # possède l'extension, mais que ce compte puisse l'installer. Utiliser ici
    # un critère plus permissif qu'`initialiser.py` ferait diverger le test de
    # ce qu'il prétend valider.
    variante = (
        "003a_vecteurs_pgvector.sql"
        if pgvector_utilisable(connexion)
        else "003b_vecteurs_tableau.sql"
    )
    # Decouvert par glob, comme `initialiser.py` — pas une liste ecrite a la
    # main. Une liste figee est ce qui a laisse passer une migration reelle
    # (005_url_candidature.sql) : le fichier existait, s'appliquait tres bien
    # en production via `initialiser.py --creer` (qui liste le dossier), mais
    # pas ici, et `pytest -m integration` echouait avec `UndefinedColumn: url`
    # sur les deux dialectes sans qu'aucune ligne du code teste ne soit en
    # cause. Memes exclusions que `initialiser.py` : 003a et 003b sont
    # exclusifs, seule la variante disponible sur ce serveur s'applique.
    for chemin in sorted(MIGRATIONS.glob("*.sql")):
        if chemin.name.startswith("003") and chemin.name != variante:
            continue
        connexion.execute(chemin.read_text(encoding="utf-8"))
    return connexion


def offres_test():
    donnees = [
        ("Alternance Data Analyst", "Apprentissage, Bac+3, SQL et Power BI.", "90 - BELFORT"),
        ("Analyste decisionnel", "Professionnalisation, Bac+5, tableaux de bord.", "75 - PARIS"),
        ("Boulanger patissier", "Apprentissage, CAP.", "90 - BELFORT"),
        ("Data Engineer", "CDI, Bac+5, pipelines de donnees.", "25 - BESANCON"),
    ]
    brutes = [
        {
            "id": f"I{i}",
            "intitule": t,
            "description": f"<p>{d}</p>",
            "entreprise": {"nom": f"Ent{i}"},
            "lieuTravail": {"libelle": v},
        }
        for i, (t, d, v) in enumerate(donnees)
    ]
    uniques, _ = dedupliquer([depuis_reponse_api(b) for b in brutes])
    return uniques


# ── Schéma ───────────────────────────────────────────────────────────────────


def test_migrations_s_appliquent(base_vierge):
    with base_vierge.cursor() as curseur:
        curseur.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
        tables = {ligne[0] for ligne in curseur.fetchall()}
    assert {"offre", "essai_collecte", "annotation", "qualification"} <= tables


def test_migrations_sont_idempotentes(base_vierge):
    """Rejouer une migration ne doit pas échouer : l'installation se relance."""
    mode = detecter(base_vierge)
    variante = (
        "003a_vecteurs_pgvector.sql"
        if mode is ModeVectoriel.PGVECTOR
        else "003b_vecteurs_tableau.sql"
    )
    # Decouvert par glob, comme `base_vierge` : voir sa note pour la raison
    # (une liste figee a deja laisse une migration reelle hors du test).
    for chemin in sorted(MIGRATIONS.glob("*.sql")):
        if chemin.name.startswith("003") and chemin.name != variante:
            continue
        base_vierge.execute(chemin.read_text(encoding="utf-8"))


def test_mode_vectoriel_detecte(base_vierge):
    assert detecter(base_vierge) in (ModeVectoriel.PGVECTOR, ModeVectoriel.TABLEAU)


# ── Déduplication, garantie par la base ──────────────────────────────────────


def test_contrainte_unique_rejette_les_doublons(base_vierge):
    """L'invariant tient dans la base, pas dans le code appelant."""
    depot = DepotOffres(base_vierge)
    lot = offres_test()

    premier = depot.enregistrer(lot)
    second = depot.enregistrer(lot)

    assert premier.inserees == len(lot)
    assert second.inserees == 0
    assert second.ignorees == len(lot)


def test_variantes_orthographiques_convergent(base_vierge):
    depot = DepotOffres(base_vierge)
    a = Offre(source_id="1", intitule="Développeur BI", entreprise="X", commune="Y")
    b = Offre(source_id="2", intitule="DEVELOPPEUR BI", entreprise="x", commune="y")

    assert depot.enregistrer([a, b]).inserees == 1


def test_comptage_du_corpus(base_vierge):
    depot = DepotOffres(base_vierge)
    depot.enregistrer(offres_test())
    assert depot.compter() == len(offres_test())


# ── Cycle vectoriel complet ──────────────────────────────────────────────────


def test_encodage_puis_recherche(base_vierge):
    """Le test qui aurait détecté le défaut du repli : écriture puis relecture."""
    depot = DepotOffres(base_vierge)
    offres = offres_test()
    depot.enregistrer(offres)

    encodeur = EncodeurDeterministe(384)
    bilan = Indexeur(depot, encodeur, taille_lot=2).indexer()

    assert bilan.offres_encodees == len(offres)
    assert depot.compter_sans_vecteur() == 0

    moteur = MoteurRecherche(base_vierge, encodeur)
    resultats = moteur.recherche_semantique(offres[0].texte_a_encoder(), k=3)

    assert resultats, "aucun resultat renvoye"
    assert resultats[0].intitule == offres[0].intitule
    assert resultats[0].score > 0.999, "l'aller-retour du vecteur est rompu"


def test_reprise_apres_interruption(base_vierge):
    depot = DepotOffres(base_vierge)
    depot.enregistrer(offres_test())
    encodeur = EncodeurDeterministe(384)

    Indexeur(depot, encodeur, taille_lot=1).indexer(maximum=2)
    assert depot.compter_sans_vecteur() == len(offres_test()) - 2

    Indexeur(depot, encodeur, taille_lot=10).indexer()
    assert depot.compter_sans_vecteur() == 0


def test_index_vectoriel_creable_si_supporte(base_vierge):
    depot = DepotOffres(base_vierge)
    depot.enregistrer(offres_test())
    Indexeur(depot, EncodeurDeterministe(384), taille_lot=10).indexer()

    sql = depot.dialecte.sql_index()
    if sql is None:
        pytest.skip("mode tableau : aucun index disponible")
    base_vierge.execute(sql)


def test_dimension_incoherente_rejetee(base_vierge):
    """Garde-fou present dans les deux modes, par type ou par contrainte CHECK."""
    depot = DepotOffres(base_vierge)
    depot.enregistrer(offres_test()[:1])
    identifiant = depot.sans_vecteur()[0][0]

    psycopg = pytest.importorskip("psycopg")
    # DataError en mode pgvector (dimension du type), IntegrityError en mode
    # tableau (contrainte CHECK). Les deux sont des erreurs de base, pas des
    # bogues Python : viser psycopg.Error couvre les deux sans masquer un
    # TypeError qui, lui, signalerait un defaut de notre code.
    with pytest.raises(psycopg.Error):
        depot.enregistrer_vecteurs([(identifiant, [0.0] * 128)])


# ── Recherche plein texte et hybride ─────────────────────────────────────────


def test_recherche_mots_cles_avec_racinisation(base_vierge):
    """La configuration francaise rapproche singulier et pluriel."""
    depot = DepotOffres(base_vierge)
    depot.enregistrer(offres_test())

    moteur = MoteurRecherche(base_vierge)
    assert moteur.recherche_mots_cles("analyste", k=5)
    assert moteur.recherche_mots_cles("analystes", k=5)


def test_recherche_mots_cles_sans_correspondance(base_vierge):
    depot = DepotOffres(base_vierge)
    depot.enregistrer(offres_test())
    assert MoteurRecherche(base_vierge).recherche_mots_cles("astronaute", k=5) == []


def test_recherche_mots_cles_sans_limite(base_vierge):
    """`k=None` doit tout renvoyer, et « SQL » ne pas confondre avec « PostgreSQL »."""
    offres = [
        Offre(source_id=f"S{i}", intitule=f"Poste {i}", description="Maîtrise de SQL.")
        for i in range(12)
    ]
    offres.append(Offre(source_id="P", intitule="Autre poste", description="PostgreSQL."))
    DepotOffres(base_vierge).enregistrer(offres)

    moteur = MoteurRecherche(base_vierge)
    assert len(moteur.recherche_mots_cles("SQL", k=5)) == 5
    assert len(moteur.recherche_mots_cles("sql", k=None)) == 12


def test_recherche_hybride_applique_les_filtres(base_vierge):
    depot = DepotOffres(base_vierge)
    depot.enregistrer(offres_test())
    encodeur = EncodeurDeterministe(384)
    Indexeur(depot, encodeur, taille_lot=10).indexer()

    moteur = MoteurRecherche(base_vierge, encodeur)
    resultats = moteur.recherche_hybride("donnees", Contraintes(alternance_uniquement=True), k=10)

    intitules = [r.intitule for r in resultats]
    assert "Data Engineer" not in intitules, "offre en CDI non filtree"


def test_rag_associe_chaque_offre_a_sa_description(base_vierge):
    depot = DepotOffres(base_vierge)
    depot.enregistrer(offres_test())
    encodeur = EncodeurDeterministe()
    Indexeur(depot, encodeur).indexer()

    # Planchers a zero : on teste la lecture des descriptions, pas le classement.
    moteur = MoteurRecherche(base_vierge, encodeur, plancher_absolu=0, plancher_relatif=0)
    sources = AssistantRAG(moteur, modele=None, k=4).recuperer("data")

    attendues = {o.intitule: o.description for o in offres_test()}
    assert len(sources) == 4
    for source in sources:
        assert source.description in attendues[source.intitule]
        assert source.description and "<p>" not in source.description


def test_scores_bornes_et_rangs_consecutifs(base_vierge):
    depot = DepotOffres(base_vierge)
    depot.enregistrer(offres_test())
    encodeur = EncodeurDeterministe(384)
    Indexeur(depot, encodeur, taille_lot=10).indexer()

    resultats = MoteurRecherche(base_vierge, encodeur).recherche_semantique("donnees", k=4)

    assert all(0.0 <= r.score <= 1.0 for r in resultats)
    assert [r.rang for r in resultats] == list(range(1, len(resultats) + 1))
    scores = [r.score for r in resultats]
    assert scores == sorted(scores, reverse=True), "resultats non ordonnes"


# ── Journal des essais ───────────────────────────────────────────────────────


def test_journal_et_rendement(base_vierge):
    depot = DepotOffres(base_vierge)
    depot.journaliser_essai({"mots_cles": "data"}, 40, 30, cout_appels=2)
    depot.journaliser_essai({"mots_cles": "data"}, 40, 10, cout_appels=2)
    depot.journaliser_essai({"mots_cles": "ia"}, 5, 5, cout_appels=1)

    stats = {str(s["requete"]): s for s in depot.rendement_par_requete()}
    assert len(stats) == 2
    data = stats["{'mots_cles': 'data'}"]
    assert data["nb_essais"] == 2
    assert data["cout_total"] == 4
    assert data["rendement"] == pytest.approx(10.0)  # 40 neuves / 4 appels


def test_verdict_invalide_rejete(base_vierge):
    depot = DepotOffres(base_vierge)
    depot.enregistrer(offres_test()[:1])
    identifiant = depot.sans_vecteur()[0][0]

    base_vierge.execute(
        "INSERT INTO qualification (offre_id, verdict, modele) VALUES (%s, 'retenue', 't')",
        (identifiant,),
    )

    psycopg = pytest.importorskip("psycopg")
    with pytest.raises(psycopg.errors.CheckViolation):
        base_vierge.execute(
            "INSERT INTO qualification (offre_id, verdict, modele) VALUES (%s, 'peut-etre', 't')",
            (identifiant,),
        )
