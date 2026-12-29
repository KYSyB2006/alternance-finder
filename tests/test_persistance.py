"""Tests de la conservation de l'encodeur ajusté.

Ce que ces tests protègent : `charger` doit refuser tout ce dont il n'est pas
sûr plutôt que de rendre un encodeur douteux. Un encodeur silencieusement
inadapté ne produit pas d'erreur — il produit des scores plausibles et faux,
ce qui est bien plus coûteux à découvrir.
"""

import sys
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE / "src"))

from indexation.persistance import charger, enregistrer  # noqa: E402

pytest.importorskip("sklearn", reason="l'encodeur TF-IDF a besoin de scikit-learn")
pytest.importorskip("joblib", reason="la conservation passe par joblib")

from indexation.encodeur_tfidf import EncodeurTfidf  # noqa: E402

CORPUS = [
    "alternance data analyst tableau de bord sql",
    "apprentissage developpeur python backend api",
    "contrat pro charge d'etudes marketing digital",
    "alternance analyste decisionnel power bi",
    "stage ingenieur donnees pipeline etl",
]


@pytest.fixture
def encodeur():
    return EncodeurTfidf(dimension=4).ajuster(CORPUS)


def test_aller_retour_conserve_les_vecteurs(tmp_path, encodeur):
    """Le point entier : le même texte doit donner le même vecteur après rechargement."""
    chemin = enregistrer(encodeur, tmp_path / "encodeur.joblib")
    recharge = charger(chemin)

    assert recharge is not None
    assert recharge.encoder([CORPUS[0]]) == encodeur.encoder([CORPUS[0]])


def test_fichier_absent_renvoie_none(tmp_path):
    assert charger(tmp_path / "jamais_ecrit.joblib") is None


def test_fichier_illisible_renvoie_none(tmp_path):
    """Un encodeur tronqué ne doit pas empêcher le service de démarrer."""
    chemin = tmp_path / "encodeur.joblib"
    chemin.write_bytes(b"ceci n'est pas un objet joblib")

    assert charger(chemin) is None


def test_dimension_differente_est_refusee(tmp_path, encodeur):
    """Recharger un encodeur de 4 dimensions quand on en attend 384 est une erreur."""
    chemin = enregistrer(encodeur, tmp_path / "encodeur.joblib")

    assert charger(chemin, attendu=EncodeurTfidf(dimension=384)) is None


def test_encodeur_non_ajuste_est_refuse(tmp_path):
    """Conserver un encodeur neuf est possible ; le recharger ne doit pas l'être."""
    chemin = enregistrer(EncodeurTfidf(dimension=4), tmp_path / "encodeur.joblib")

    assert charger(chemin) is None


def test_signature_incompatible_est_refusee(tmp_path, encodeur):
    """Une version de scikit-learn différente invalide le fichier."""
    import joblib

    chemin = tmp_path / "encodeur.joblib"
    enregistrer(encodeur, chemin)
    contenu = joblib.load(chemin)
    contenu["signature"]["sklearn"] = "0.0.0-inexistante"
    joblib.dump(contenu, chemin)

    assert charger(chemin) is None


def test_changer_de_base_invalide_l_encodeur(tmp_path, encodeur):
    """Le cas concret : passer du corpus de démonstration aux vraies offres.

    Sans ce contrôle, le vocabulaire construit sur des offres fictives servait
    à encoder les offres réelles, sans qu'aucune erreur ne le signale.
    """
    chemin = enregistrer(encodeur, tmp_path / "e.joblib", base="alternance_demo", ajuste_sur=5)

    assert charger(chemin, base="alternance_demo") is not None
    assert charger(chemin, base="alternance") is None


def test_encodeur_sans_base_enregistree_reste_utilisable(tmp_path, encodeur):
    """Compatibilité : un fichier écrit avant ce contrôle ne doit pas tout bloquer."""
    chemin = enregistrer(encodeur, tmp_path / "e.joblib")

    assert charger(chemin, base="alternance") is not None


def test_corpus_beaucoup_plus_gros_alerte_sans_refuser(tmp_path, encodeur, caplog):
    """Un vocabulaire dépassé se signale, il ne se corrige pas d'autorité.

    Réajuster invaliderait tous les vecteurs stockés : c'est une décision qui
    revient à qui lance la commande, pas à une heuristique.
    """
    chemin = enregistrer(encodeur, tmp_path / "e.joblib", base="alternance", ajuste_sur=200)

    with caplog.at_level("WARNING"):
        recharge = charger(chemin, base="alternance", taille_corpus=6000)

    assert recharge is not None
    assert "--reajuster" in caplog.text


def test_taille_d_ajustement_inconnue_alerte(tmp_path, encodeur, caplog):
    chemin = enregistrer(encodeur, tmp_path / "e.joblib")

    with caplog.at_level("WARNING"):
        assert charger(chemin, taille_corpus=2362) is not None

    assert "--reajuster" in caplog.text


def test_corpus_stable_n_alerte_pas(tmp_path, encodeur, caplog):
    chemin = enregistrer(encodeur, tmp_path / "e.joblib", base="alternance", ajuste_sur=200)

    with caplog.at_level("WARNING"):
        assert charger(chemin, base="alternance", taille_corpus=260) is not None

    assert "--reajuster" not in caplog.text


def test_ecriture_ne_laisse_pas_de_fichier_partiel(tmp_path, encodeur):
    chemin = enregistrer(encodeur, tmp_path / "encodeur.joblib")

    assert chemin.exists()
    assert list(tmp_path.glob("*.partiel")) == []
