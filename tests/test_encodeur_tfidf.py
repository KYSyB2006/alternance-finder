"""Tests de l'encodeur TF-IDF.

Ce module n'avait aucun test sur sa méthode centrale, `encoder`, alors qu'il
est l'encodeur **réellement utilisé** dès que sentence-transformers n'est pas
installé — c'est-à-dire dans l'installation par défaut, et donc dans toutes les
captures et démonstrations du projet.

L'invariant décisif est la **norme unitaire**. Toute l'abstraction
`stockage_vectoriel` repose dessus : pour deux vecteurs de norme 1, la
similarité cosinus égale le produit scalaire, ce qui permet au repli sans
pgvector de calculer `1 - SUM(a*b)` et d'obtenir la même distance que
l'opérateur `<=>`. Si l'encodeur cessait de normaliser, les deux dialectes
divergeraient en silence — les scores resteraient plausibles, simplement faux.

Les tests s'ignorent si scikit-learn est absent : c'est une dépendance
optionnelle, déclarée dans `requirements-ml.txt`.
"""

import math
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

pytest.importorskip("sklearn", reason="scikit-learn absent : encodeur TF-IDF non testable")

from indexation.encodeur_tfidf import EncodeurNonAjuste, EncodeurTfidf  # noqa: E402

CORPUS = [
    "Alternance Data Analyst",
    "Apprentissage chargee d'etudes statistiques",
    "Boulanger patissier",
    "Plombier chauffagiste",
    "Developpeur Python back-end",
    "Assistant controle de gestion",
]


def norme(vecteur):
    return math.sqrt(sum(x * x for x in vecteur))


# ── Ajustement préalable ─────────────────────────────────────────────────────


def test_encoder_avant_ajustement_leve():
    """Le vocabulaire dépend du corpus : encoder avant n'a pas de sens.

    Échouer explicitement vaut mieux que renvoyer des vecteurs sur un
    vocabulaire vide, qui produiraient un classement arbitraire sans erreur.
    """
    with pytest.raises(EncodeurNonAjuste, match="ajuster"):
        EncodeurTfidf(dimension=8).encoder(["data analyst"])


def test_ajuster_renvoie_l_encodeur():
    """Permet l'enchaînement `EncodeurTfidf().ajuster(corpus)`, utilisé partout."""
    encodeur = EncodeurTfidf(dimension=8)
    assert encodeur.ajuster(CORPUS) is encodeur


def test_ajuste_expose_son_etat():
    encodeur = EncodeurTfidf(dimension=8)
    assert encodeur.ajuste is False
    encodeur.ajuster(CORPUS)
    assert encodeur.ajuste is True


# ── Invariant de norme ───────────────────────────────────────────────────────


def test_vecteurs_de_norme_unitaire():
    """L'invariant dont dépend l'équivalence des deux dialectes SQL."""
    encodeur = EncodeurTfidf(dimension=16).ajuster(CORPUS)
    for vecteur in encodeur.encoder(CORPUS):
        assert norme(vecteur) == pytest.approx(1.0, abs=1e-9)


def test_norme_unitaire_sur_texte_inconnu():
    encodeur = EncodeurTfidf(dimension=16).ajuster(CORPUS)
    (vecteur,) = encodeur.encoder(["Technicien de maintenance industrielle"])
    assert norme(vecteur) == pytest.approx(1.0, abs=1e-9)


# ── Dimension ────────────────────────────────────────────────────────────────


def test_dimension_respectee():
    """La colonne SQL est de largeur fixe : un écart provoque un rejet PostgreSQL."""
    encodeur = EncodeurTfidf(dimension=32).ajuster(CORPUS)
    for vecteur in encodeur.encoder(CORPUS):
        assert len(vecteur) == 32


def test_dimension_tenue_malgre_un_corpus_plus_petit():
    """La SVD ne peut rendre plus de composantes qu'il n'y a de documents.

    Le complément par des zéros existe pour cette raison : sans lui, un corpus
    de démonstration produirait des vecteurs trop courts et l'insertion
    échouerait sur le type `vector(384)`.
    """
    encodeur = EncodeurTfidf(dimension=64).ajuster(CORPUS[:3])
    for vecteur in encodeur.encoder(CORPUS[:3]):
        assert len(vecteur) == 64
        assert norme(vecteur) == pytest.approx(1.0, abs=1e-9)


@pytest.mark.filterwarnings("ignore:invalid value encountered in divide:RuntimeWarning")
def test_corpus_d_un_seul_document():
    # L'avertissement vient de scikit-learn, qui calcule un ratio de variance
    # expliquee sur une variance totale nulle — inevitable avec un document
    # unique, et sans effet sur les vecteurs produits, seule chose verifiee ici.
    encodeur = EncodeurTfidf(dimension=32).ajuster(["Alternance Data Analyst"])
    (vecteur,) = encodeur.encoder(["Alternance Data Analyst"])
    assert len(vecteur) == 32


def test_dimension_exposee_coherente_avec_la_sortie():
    encodeur = EncodeurTfidf(dimension=24).ajuster(CORPUS)
    (vecteur,) = encodeur.encoder(["data"])
    assert len(vecteur) == encodeur.dimension


# ── Texte sans signal ────────────────────────────────────────────────────────


def test_texte_hors_vocabulaire_donne_un_vecteur_nul():
    """Comportement volontaire, et raison d'être du filtrage à l'indexation.

    Un vecteur nul n'a pas de direction : sa distance cosinus est indéfinie.
    `Indexeur` refuse donc de l'écrire, faute de quoi pgvector renverrait NaN
    là où le repli renvoie 1.0, et le classement dépendrait du serveur.
    """
    encodeur = EncodeurTfidf(dimension=16).ajuster(CORPUS)
    (vecteur,) = encodeur.encoder([""])
    assert norme(vecteur) == 0.0
    assert len(vecteur) == 16


def test_liste_vide_donne_liste_vide():
    encodeur = EncodeurTfidf(dimension=8).ajuster(CORPUS)
    assert encodeur.encoder([]) == []


# ── Sémantique du classement ─────────────────────────────────────────────────


def test_texte_identique_donne_le_vecteur_identique():
    """Le déterminisme conditionne la reproductibilité de l'évaluation."""
    encodeur = EncodeurTfidf(dimension=16).ajuster(CORPUS)
    a, b = encodeur.encoder(["Data Analyst", "Data Analyst"])
    assert a == b


def test_textes_proches_plus_semblables_que_textes_eloignes():
    """Le minimum qu'on attend : « analyst » plus proche de « analyste » que de « plombier ».

    Test de l'ordre plutôt que de valeurs absolues : celles-ci dépendent du
    corpus d'ajustement et se briseraient au moindre changement, sans que la
    propriété qui compte soit en cause.
    """
    encodeur = EncodeurTfidf(dimension=16).ajuster(CORPUS)
    requete, proche, loin = encodeur.encoder(
        ["Data Analyst", "Data Analyste junior", "Plombier chauffagiste"]
    )

    def cosinus(u, v):
        return sum(a * b for a, b in zip(u, v, strict=True))

    assert cosinus(requete, proche) > cosinus(requete, loin)


def test_encodage_independant_de_la_taille_du_lot():
    """Encoder par lots ne doit pas changer le résultat.

    L'indexeur travaille par lots de 200 : si la sortie en dépendait, deux
    exécutions du même corpus produiraient des vecteurs différents et les
    mesures ne seraient plus comparables.
    """
    encodeur = EncodeurTfidf(dimension=16).ajuster(CORPUS)
    ensemble = encodeur.encoder(CORPUS)
    morceaux = encodeur.encoder(CORPUS[:2]) + encodeur.encoder(CORPUS[2:])

    for u, v in zip(ensemble, morceaux, strict=True):
        for a, b in zip(u, v, strict=True):
            assert a == pytest.approx(b, abs=1e-12)


# ── Identité du modèle ───────────────────────────────────────────────────────


def test_le_nom_decrit_la_configuration():
    """Le nom est journalisé avec les vecteurs : il doit permettre de les rejouer.

    Deux corpus encodés par des réglages différents donnent des distances
    incomparables, sans que rien ne le signale dans les résultats.
    """
    nom = EncodeurTfidf(dimension=384, plage_ngrammes=(3, 5)).nom
    assert "384" in nom and "3" in nom and "5" in nom

    assert EncodeurTfidf(dimension=128).nom != EncodeurTfidf(dimension=384).nom
    assert EncodeurTfidf(plage_ngrammes=(2, 4)).nom != EncodeurTfidf(plage_ngrammes=(3, 5)).nom
