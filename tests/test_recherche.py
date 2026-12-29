"""Tests du moteur de recherche.

Le SQL émis et la normalisation des scores sont vérifiés sur connexion simulée.
La pertinence réelle des résultats ne se teste pas ici : elle relève du jeu
annoté et des métriques du jalon J13.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from indexation.encodeur import EncodeurDeterministe  # noqa: E402
from recherche.moteur import (  # noqa: E402
    MoteurRecherche,
    Resultat,
    filtrer_par_pertinence,
    ordonner_deterministe,
    score_depuis_distance,
)
from stockage_vectoriel import DialecteVectoriel, ModeVectoriel  # noqa: E402

PGVECTOR = DialecteVectoriel(ModeVectoriel.PGVECTOR)
TABLEAU = DialecteVectoriel(ModeVectoriel.TABLEAU)


class FauxCurseur:
    def __init__(self, journal, resultats):
        self.journal = journal
        self.resultats = resultats
        self._dernier = []

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def execute(self, sql, params=None):
        self.journal.append((sql, params))
        self._dernier = self.resultats.pop(0) if self.resultats else []

    def fetchall(self):
        return self._dernier


class FausseConnexion:
    def __init__(self, resultats=None):
        self.journal = []
        self.resultats = list(resultats or [])

    def cursor(self):
        return FauxCurseur(self.journal, self.resultats)


# ── Format des parametres vectoriels ─────────────────────────────────────────


def test_parametre_pgvector_est_un_litteral_textuel():
    assert PGVECTOR.parametre([0.5, -0.25]) == "[0.5,-0.25]"


def test_parametre_tableau_est_une_liste():
    assert TABLEAU.parametre([0.5, -0.25]) == [0.5, -0.25]


def test_parametre_vecteur_vide():
    assert PGVECTOR.parametre([]) == "[]"
    assert TABLEAU.parametre([]) == []


# ── Départage déterministe entre les deux dialectes ──────────────────────────


def test_deux_distances_quasi_egales_sont_departagees_par_id():
    """Le cas réellement observé : le même couple, les deux bases, deux ordres.

    Les distances viennent d'un vrai relevé — pgvector renvoyait 0,380134 et
    0,380135 là où le repli renvoyait l'inverse. Sans départage, l'ordre suivait
    ce bruit de représentation.
    """
    pgvector = [(105, "b", 0.3801341), (55, "a", 0.3801346)]
    repli = [(55, "a", 0.3801344), (105, "b", 0.3801343)]
    assert [ligne[0] for ligne in ordonner_deterministe(pgvector)] == [55, 105]
    assert [ligne[0] for ligne in ordonner_deterministe(repli)] == [55, 105]


def test_le_departage_ne_reordonne_pas_des_distances_distinctes():
    """La tolérance doit rester très en dessous d'un écart de pertinence réel."""
    lignes = [(9, "loin", 0.42), (1, "proche", 0.11)]
    assert [ligne[0] for ligne in ordonner_deterministe(lignes)] == [1, 9]


def test_le_departage_accepte_une_liste_vide():
    assert ordonner_deterministe([]) == []


def test_moteur_refuse_un_encodeur_non_ajuste():
    """Echec au demarrage plutot qu'a la premiere recherche.

    Un encodeur TF-IDF non ajuste satisfait le protocole — il a bien une
    methode encoder — mais leve des que celle-ci est appelee. Sans ce
    controle, le service demarre normalement et n'echoue que devant
    l'utilisatrice.
    """
    from indexation.encodeur_tfidf import EncodeurTfidf

    with pytest.raises(ValueError, match="non ajuste"):
        MoteurRecherche(FausseConnexion(), EncodeurTfidf(), dialecte=PGVECTOR)


def test_moteur_accepte_un_encodeur_ajuste():
    from indexation.encodeur_tfidf import EncodeurTfidf

    encodeur = EncodeurTfidf(dimension=8).ajuster(["data analyst", "boulanger", "plombier"])
    assert MoteurRecherche(FausseConnexion(), encodeur, dialecte=PGVECTOR) is not None


# ── Resultat ─────────────────────────────────────────────────────────────────


def test_resultat_lisible():
    r = Resultat(1, "Data Analyst", "Acme", "Belfort", 0.87, 3)
    assert "Data Analyst" in str(r) and "Belfort" in str(r) and "0.870" in str(r)


def test_resultat_sans_commune():
    assert "—" not in str(Resultat(1, "Data Analyst", None, None, 0.5, 1))


# ── S0 : mots-clés ───────────────────────────────────────────────────────────


def test_mots_cles_utilise_le_francais():
    connexion = FausseConnexion(resultats=[[(1, "Data Analyst", "Acme", "Belfort", None, 0.8)]])
    MoteurRecherche(connexion).recherche_mots_cles("data analyst")

    sql, params = connexion.journal[0]
    assert "plainto_tsquery('french'" in sql
    assert "recherche_tsv @@" in sql
    assert params[0] == "data analyst"


def test_mots_cles_expose_l_url_de_candidature():
    connexion = FausseConnexion(
        resultats=[[(1, "Data Analyst", "Acme", "Belfort", "https://x.example/postuler", 0.8)]]
    )
    resultats = MoteurRecherche(connexion).recherche_mots_cles("data analyst")
    assert resultats[0].url == "https://x.example/postuler"


def test_mots_cles_normalise_les_scores():
    """ts_rank n'est pas borné : on ramène au meilleur du lot."""
    connexion = FausseConnexion(
        resultats=[
            [
                (1, "A", None, None, None, 0.8),
                (2, "B", None, None, None, 0.4),
                (3, "C", None, None, None, 0.2),
            ]
        ]
    )

    resultats = MoteurRecherche(connexion).recherche_mots_cles("x")

    assert resultats[0].score == pytest.approx(1.0)
    assert resultats[1].score == pytest.approx(0.5)
    assert resultats[2].score == pytest.approx(0.25)


def test_mots_cles_numerote_les_rangs_a_partir_de_1():
    connexion = FausseConnexion(
        resultats=[
            [
                (1, "A", None, None, None, 0.9),
                (2, "B", None, None, None, 0.5),
            ]
        ]
    )
    resultats = MoteurRecherche(connexion).recherche_mots_cles("x")
    assert [r.rang for r in resultats] == [1, 2]


def test_mots_cles_aucun_resultat():
    connexion = FausseConnexion(resultats=[[]])
    assert MoteurRecherche(connexion).recherche_mots_cles("introuvable") == []


def test_mots_cles_scores_tous_nuls_ne_divise_pas_par_zero():
    connexion = FausseConnexion(resultats=[[(1, "A", None, None, None, 0.0)]])
    resultats = MoteurRecherche(connexion).recherche_mots_cles("x")
    assert resultats[0].score == 0.0


def test_requete_vide_ne_touche_pas_la_base():
    connexion = FausseConnexion()
    assert MoteurRecherche(connexion).recherche_mots_cles("   ") == []
    assert connexion.journal == []


def test_mots_cles_respecte_k():
    connexion = FausseConnexion(resultats=[[]])
    MoteurRecherche(connexion).recherche_mots_cles("x", k=25)
    assert connexion.journal[0][1][2] == 25


# ── S1 : sémantique ──────────────────────────────────────────────────────────


def test_semantique_sans_encodeur_leve_une_erreur_claire():
    with pytest.raises(ValueError, match="aucun encodeur"):
        MoteurRecherche(FausseConnexion()).recherche_semantique("data")


def test_semantique_emet_l_operateur_cosinus():
    connexion = FausseConnexion(resultats=[[(1, "A", None, None, None, 0.1)]])
    MoteurRecherche(connexion, EncodeurDeterministe(8), dialecte=PGVECTOR).recherche_semantique(
        "data"
    )

    sql, params = connexion.journal[0]
    assert "vecteur <=> %s::vector" in sql
    assert "vecteur IS NOT NULL" in sql
    assert params[0].startswith("[") and params[0].endswith("]")


def test_semantique_expose_l_url_de_candidature():
    connexion = FausseConnexion(
        resultats=[[(1, "A", None, None, "https://x.example/postuler", 0.1)]]
    )
    resultats = MoteurRecherche(
        connexion, EncodeurDeterministe(8), dialecte=PGVECTOR
    ).recherche_semantique("data")
    assert resultats[0].url == "https://x.example/postuler"


def test_semantique_convertit_distance_en_similarite():
    """Distance 0 -> score 1 ; distance 1 -> score 0."""
    connexion = FausseConnexion(
        resultats=[
            [
                (1, "A", None, None, None, 0.0),
                (2, "B", None, None, None, 0.25),
                (3, "C", None, None, None, 1.0),
            ]
        ]
    )

    # Planchers desactives : ce test porte sur la conversion distance -> score,
    # pas sur le filtrage de pertinence, qui ecarterait justement le 0.0.
    resultats = MoteurRecherche(
        connexion,
        EncodeurDeterministe(8),
        dialecte=PGVECTOR,
        plancher_absolu=0.0,
        plancher_relatif=0.0,
    ).recherche_semantique("x")

    assert resultats[0].score == pytest.approx(1.0)
    assert resultats[1].score == pytest.approx(0.75)
    assert resultats[2].score == pytest.approx(0.0)


def test_semantique_score_jamais_negatif():
    """La distance cosinus monte à 2 pour des vecteurs opposés."""
    connexion = FausseConnexion(resultats=[[(1, "A", None, None, None, 1.8)]])
    resultats = MoteurRecherche(
        connexion,
        EncodeurDeterministe(8),
        dialecte=PGVECTOR,
        plancher_absolu=0.0,
        plancher_relatif=0.0,
    ).recherche_semantique("x")
    assert resultats[0].score == 0.0


def test_semantique_requete_vide():
    connexion = FausseConnexion()
    assert (
        MoteurRecherche(connexion, EncodeurDeterministe(8), dialecte=PGVECTOR).recherche_semantique(
            ""
        )
        == []
    )
    assert connexion.journal == []


def test_semantique_encode_la_requete_pas_le_corpus():
    """Une seule requête envoyée à l'encodeur, quel que soit k."""

    class EncodeurCompteur(EncodeurDeterministe):
        def __init__(self):
            super().__init__(8)
            self.textes_recus = []

        def encoder(self, textes):
            self.textes_recus.extend(textes)
            return super().encoder(textes)

    encodeur = EncodeurCompteur()
    connexion = FausseConnexion(resultats=[[]])
    MoteurRecherche(connexion, encodeur, dialecte=PGVECTOR).recherche_semantique(
        "data analyst", k=50
    )

    assert encodeur.textes_recus == ["data analyst"]


# ── Comparaison ──────────────────────────────────────────────────────────────


def test_comparer_renvoie_les_deux_systemes():
    connexion = FausseConnexion(
        resultats=[
            [(1, "A", None, None, None, 0.9)],
            [(2, "B", None, None, None, 0.1)],
        ]
    )

    systemes = MoteurRecherche(connexion, EncodeurDeterministe(8), dialecte=PGVECTOR).comparer(
        "data"
    )

    assert set(systemes) == {"S0", "S1"}
    assert systemes["S0"][0].offre_id == 1
    assert systemes["S1"][0].offre_id == 2


def test_comparer_sans_encodeur_ne_donne_que_la_reference():
    connexion = FausseConnexion(resultats=[[(1, "A", None, None, None, 0.9)]])
    systemes = MoteurRecherche(connexion).comparer("data")
    assert set(systemes) == {"S0"}


# ── Dialecte de stockage ─────────────────────────────────────────────────────


def test_semantique_repli_tableau_emet_un_produit_scalaire():
    """Le repli n'utilise ni l'operateur <=> ni le type vector.

    Ce test est la garantie que le second chemin n'est pas du code mort : il
    l'etait jusqu'a ce que le dialecte soit introduit, et la migration 003b
    proposait un repli que le moteur ne savait pas exploiter.
    """
    connexion = FausseConnexion(resultats=[[(1, "A", None, None, None, 0.2)]])
    MoteurRecherche(connexion, EncodeurDeterministe(8), dialecte=TABLEAU).recherche_semantique(
        "data"
    )

    sql, params = connexion.journal[0]
    assert "<=>" not in sql
    assert "::vector" not in sql
    assert "unnest(vecteur" in sql
    assert "::float8[]" in sql
    assert isinstance(params[0], list)


def test_les_deux_dialectes_produisent_la_meme_forme_de_resultat():
    """Seul le SQL differe : l'appelant ne doit voir aucune difference."""
    sorties = {}
    for nom, dialecte in (("pgvector", PGVECTOR), ("tableau", TABLEAU)):
        connexion = FausseConnexion(
            resultats=[
                [
                    (1, "Data Analyst", "Acme", "Belfort", None, 0.0),
                    (2, "Autre", None, None, None, 0.5),
                ]
            ]
        )
        sorties[nom] = MoteurRecherche(
            connexion, EncodeurDeterministe(8), dialecte=dialecte
        ).recherche_semantique("x")

    assert sorties["pgvector"] == sorties["tableau"]
    assert sorties["pgvector"][0].score == pytest.approx(1.0)


def test_distance_nulle_pour_vecteurs_identiques_dans_les_deux_modes():
    """Contrat commun aux deux dialectes : 0 signifie « identique »."""
    assert "1 -" in TABLEAU.expression_distance()  # 1 - produit scalaire
    assert "<=>" in PGVECTOR.expression_distance()


def test_index_disponible_seulement_en_pgvector():
    assert PGVECTOR.sql_index() is not None
    assert "hnsw" in PGVECTOR.sql_index()
    assert TABLEAU.sql_index() is None


def test_hybride_fonctionne_dans_les_deux_dialectes():
    from recherche.filtres import Contraintes

    for dialecte in (PGVECTOR, TABLEAU):
        connexion = FausseConnexion(
            resultats=[
                [
                    (
                        1,
                        "Alternance Data Analyst",
                        "Acme",
                        "90 - BELFORT",
                        "Apprentissage, Bac+3",
                        "https://x.example/postuler",
                        0.1,
                    ),
                    (2, "Data Engineer", "Globex", "75 - PARIS", "CDI, Bac+5", None, 0.2),
                ]
            ]
        )
        resultats = MoteurRecherche(
            connexion, EncodeurDeterministe(8), dialecte=dialecte
        ).recherche_hybride("data", Contraintes(alternance_uniquement=True), k=5)
        assert len(resultats) == 1
        assert resultats[0].offre_id == 1
        assert resultats[0].url == "https://x.example/postuler"


# ── Conversion distance -> score ─────────────────────────────────────────────
#
# Cette conversion est le dernier point ou une valeur aberrante venue de la
# base peut atteindre l'utilisatrice. pgvector renvoie NaN pour tout vecteur
# nul ; laisse passer, il produit `{"score": NaN}`, qui n'est pas du JSON
# valide et fait echouer l'analyse cote client loin de sa cause.


def test_distance_nulle_donne_le_score_maximal():
    assert score_depuis_distance(0.0) == 1.0


def test_distance_opposee_donne_zero():
    """La distance cosinus vaut 2 pour deux vecteurs opposes."""
    assert score_depuis_distance(2.0) == 0.0


def test_score_decroit_avec_la_distance():
    scores = [score_depuis_distance(d) for d in (0.0, 0.25, 0.5, 1.0, 2.0)]
    assert scores == sorted(scores, reverse=True)


def test_nan_donne_zero_et_non_nan():
    """Le cas pgvector sur vecteur nul."""
    resultat = score_depuis_distance(float("nan"))
    assert resultat == 0.0
    assert resultat == resultat  # pas un NaN


def test_score_toujours_serialisable_en_json():
    """Verification directe de la consequence qui compte."""
    import json

    for distance in (0.0, 1.0, 2.0, float("nan"), -0.0):
        texte = json.dumps({"score": score_depuis_distance(distance)})
        assert "NaN" not in texte and "Infinity" not in texte


@pytest.mark.parametrize("distance", [-0.1, -1e-9])
def test_distance_legerement_negative_bornee_a_un(distance):
    """L'arithmetique flottante peut rendre -1e-17 pour deux vecteurs egaux."""
    assert score_depuis_distance(distance) == 1.0


def test_score_reste_dans_les_bornes_du_modele_http():
    """`ResultatSortie` impose 0 <= score <= 1 : sortir des bornes donne un 500."""
    for distance in (-5.0, 0.0, 1.0, 2.0, 10.0, float("nan")):
        assert 0.0 <= score_depuis_distance(distance) <= 1.0


# ── Plancher de pertinence ───────────────────────────────────────────────────
#
# Constate a l'usage : une contrainte selective ecarte les bonnes offres, et la
# recherche complete jusqu'a k avec ce qui reste. Sur « analyse de donnees »
# filtree sur le departement 90, cela remontait un boulanger-patissier a 0.03 et
# un plombier a 0.00 — deux offres bien situees, sans aucun rapport avec la
# requete.


def test_les_resultats_sans_rapport_sont_ecartes():
    connexion = FausseConnexion(
        resultats=[
            [
                (1, "Data Analyst", None, None, None, 0.2),  # score 0.80
                (2, "Boulanger", None, None, None, 0.97),  # score 0.03
                (3, "Plombier", None, None, None, 1.0),  # score 0.00
            ]
        ]
    )

    resultats = MoteurRecherche(
        connexion, EncodeurDeterministe(8), dialecte=PGVECTOR
    ).recherche_semantique("analyse de donnees")

    assert [r.intitule for r in resultats] == ["Data Analyst"]


def test_les_rangs_sont_renumerotes():
    """Un trou dans la numerotation ferait croire a une perte de donnees."""
    connexion = FausseConnexion(
        resultats=[
            [
                (1, "A", None, None, None, 0.1),
                (2, "Bruit", None, None, None, 0.99),
                (3, "B", None, None, None, 0.3),
            ]
        ]
    )

    resultats = MoteurRecherche(
        connexion, EncodeurDeterministe(8), dialecte=PGVECTOR
    ).recherche_semantique("x")

    assert [r.rang for r in resultats] == list(range(1, len(resultats) + 1))


def test_plancher_relatif_s_adapte_a_l_echelle():
    """Les encodeurs ne produisent pas les memes echelles de score.

    Le cas isole ici : un resultat a 0.08, donc au-dessus du plancher absolu
    de 0.05, mais au-dessous des 15 % du meilleur resultat, qui est a 0.80.
    Le plancher absolu seul l'aurait laisse passer.
    """
    connexion = FausseConnexion(
        resultats=[[(1, "A", None, None, None, 0.2), (2, "Faible", None, None, None, 0.92)]]
    )

    resultats = MoteurRecherche(
        connexion, EncodeurDeterministe(8), dialecte=PGVECTOR
    ).recherche_semantique("x")

    assert [r.intitule for r in resultats] == ["A"]


def test_plancher_absolu_agit_quand_tout_est_mauvais():
    """Le plancher relatif seul laisserait tout passer si le meilleur est faible.

    Deux resultats a 0.03 et 0.02 : le second vaut les deux tiers du premier et
    survivrait au seul critere relatif, alors qu'aucun des deux n'a de rapport
    avec la requete.
    """
    connexion = FausseConnexion(
        resultats=[[(1, "Bruit", None, None, None, 0.97), (2, "Bruit2", None, None, None, 0.98)]]
    )

    resultats = MoteurRecherche(
        connexion, EncodeurDeterministe(8), dialecte=PGVECTOR
    ).recherche_semantique("x")

    assert resultats == []


def test_le_plancher_s_applique_aussi_a_s2():
    """Sinon un ecart entre S1 et S2 viendrait du seuil, pas de la methode."""
    from recherche.filtres import Contraintes

    connexion = FausseConnexion(
        resultats=[
            [
                (1, "Alternance Data Analyst", None, "90 - BELFORT", None, None, 0.2),
                (2, "Alternance Boulanger", None, "90 - BELFORT", None, None, 0.98),
            ]
        ]
    )

    resultats = MoteurRecherche(
        connexion, EncodeurDeterministe(8), dialecte=PGVECTOR
    ).recherche_hybride("analyse de donnees", Contraintes(departements=frozenset({"90"})), k=5)

    assert [r.intitule for r in resultats] == ["Alternance Data Analyst"]


def test_planchers_desactivables():
    """Permet de mesurer ce que le plancher change, plutot que de le supposer."""
    connexion = FausseConnexion(
        resultats=[[(1, "A", None, None, None, 0.5), (2, "B", None, None, None, 1.0)]]
    )

    resultats = MoteurRecherche(
        connexion,
        EncodeurDeterministe(8),
        dialecte=PGVECTOR,
        plancher_absolu=0.0,
        plancher_relatif=0.0,
    ).recherche_semantique("x")

    assert len(resultats) == 2


def test_filtrer_par_pertinence_sur_liste_vide():
    assert filtrer_par_pertinence([]) == []
