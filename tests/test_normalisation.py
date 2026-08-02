"""Tests de la normalisation et de la déduplication.

Ces tests sont la garantie que le corpus reste propre. Ils couvrent en priorité
les cas limites réels observés sur des offres d'emploi : accents perdus, casse
variable, entreprise absente, HTML résiduel.
"""

import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from collecte.normalisation import (  # noqa: E402
    Offre,
    calculer_empreinte,
    dedupliquer,
    depuis_reponse_api,
    nettoyer_html,
    normaliser,
    retirer_accents,
)

# ── Normalisation ────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "entree,attendu",
    [
        ("Développeur", "developpeur"),
        ("DÉVELOPPEUR", "developpeur"),
        ("  Data   Analyst  ", "data analyst"),
        ("Chargé d'études", "charge d etudes"),
        ("Data/IA", "data ia"),
        ("<p>Analyste <b>BI</b></p>", "analyste bi"),
        ("", ""),
        (None, ""),
    ],
)
def test_normaliser(entree, attendu):
    assert normaliser(entree) == attendu


def test_retirer_accents_couvre_les_cas_francais():
    assert retirer_accents("àâäéèêëîïôöùûüÿçÀÉÇ") == "aaaeeeeiioouuuycAEC"


# ── Empreinte ────────────────────────────────────────────────────────────────


def test_empreinte_insensible_aux_accents_et_a_la_casse():
    """Le cas le plus fréquent : la même offre ressaisie sans accents."""
    a = calculer_empreinte("Développeur Données", "Acme", "Belfort")
    b = calculer_empreinte("DEVELOPPEUR DONNEES", "acme", "BELFORT")
    assert a == b


def test_empreinte_insensible_a_la_ponctuation_et_aux_espaces():
    a = calculer_empreinte("Data-Analyst (H/F)", "Acme SA", "Belfort")
    b = calculer_empreinte("Data Analyst H F", "Acme  SA", " Belfort ")
    assert a == b


def test_empreinte_distingue_des_offres_differentes():
    base = calculer_empreinte("Data Analyst", "Acme", "Belfort")
    assert base != calculer_empreinte("Data Engineer", "Acme", "Belfort")
    assert base != calculer_empreinte("Data Analyst", "Globex", "Belfort")
    assert base != calculer_empreinte("Data Analyst", "Acme", "Lyon")


def test_empreinte_sans_collision_par_concatenation():
    """("ab","c",…) et ("a","bc",…) ne doivent pas se confondre.

    C'est le piège classique d'une empreinte construite par concaténation sans
    séparateur fiable.
    """
    assert calculer_empreinte("ab", "c", "x") != calculer_empreinte("a", "bc", "x")


def test_empreinte_calculable_sans_entreprise():
    """Les cabinets de recrutement laissent souvent ce champ vide."""
    empreinte = calculer_empreinte("Data Analyst", None, "Belfort")
    assert len(empreinte) == 64
    assert empreinte != calculer_empreinte("Data Analyst", "Acme", "Belfort")


def test_empreinte_est_deterministe():
    args = ("Data Analyst", "Acme", "Belfort")
    assert calculer_empreinte(*args) == calculer_empreinte(*args)


# ── Modèle Offre ─────────────────────────────────────────────────────────────


def test_offre_calcule_son_empreinte_a_la_construction():
    offre = Offre(source_id="1", intitule="Data Analyst", entreprise="Acme", commune="Belfort")
    assert offre.empreinte == calculer_empreinte("Data Analyst", "Acme", "Belfort")


def test_texte_a_encoder_privilegie_l_intitule():
    offre = Offre(source_id="1", intitule="Data Analyst", description="Rejoignez-nous !")
    texte = offre.texte_a_encoder()
    assert texte.startswith("Data Analyst")
    assert "Rejoignez-nous" in texte


def test_texte_a_encoder_tronque_les_longues_descriptions():
    offre = Offre(source_id="1", intitule="Data Analyst", description="x" * 5000)
    assert len(offre.texte_a_encoder()) < 2000


def test_texte_a_encoder_sans_description():
    offre = Offre(source_id="1", intitule="Data Analyst")
    assert offre.texte_a_encoder() == "Data Analyst"


def test_texte_a_encoder_retire_le_html():
    """Régression : les balises partaient telles quelles vers l'encodeur.

    Détecté par le test d'intégration, invisible en test unitaire tant qu'on
    ne regardait pas le texte réellement produit.
    """
    offre = Offre(
        source_id="1",
        intitule="<b>Data Analyst</b>",
        description="<p>Analyses de <strong>données</strong>.</p>",
    )
    texte = offre.texte_a_encoder()
    assert "<" not in texte and ">" not in texte
    assert "Data Analyst" in texte
    assert "données" in texte


def test_texte_a_encoder_preserve_casse_et_accents():
    """À l'inverse de l'empreinte, l'encodage a besoin du texte naturel."""
    offre = Offre(source_id="1", intitule="Chargé d'Études Statistiques")
    assert offre.texte_a_encoder() == "Chargé d'Études Statistiques"


def test_texte_a_encoder_tronque_apres_nettoyage():
    """Tronquer avant nettoyage couperait au milieu d'une balise."""
    description = "<p>" + ("mot " * 2000) + "</p>"
    texte = Offre(source_id="1", intitule="T", description=description).texte_a_encoder()
    assert "<" not in texte
    assert len(texte) <= 1502


# ── Nettoyage HTML ───────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "entree,attendu",
    [
        ("<p>Bonjour</p>", "Bonjour"),
        ("<div class='x'>Data</div>", "Data"),
        ("Analyses&nbsp;de&nbsp;données", "Analyses de données"),
        ("Recherche &amp; développement", "Recherche & développement"),
        ("Caf&eacute;", "Café"),
        ("<br/>Ligne<br/>Suite", "Ligne Suite"),
        ("  espaces   multiples  ", "espaces multiples"),
        ("", ""),
        (None, ""),
    ],
)
def test_nettoyer_html(entree, attendu):
    assert nettoyer_html(entree) == attendu


def test_nettoyer_html_conserve_la_ponctuation_et_la_casse():
    """C'est ce qui distingue nettoyer_html de normaliser."""
    entree = "<p>Data Analyst (H/F) — CDD, 12 mois.</p>"
    assert nettoyer_html(entree) == "Data Analyst (H/F) — CDD, 12 mois."
    assert normaliser(entree) == "data analyst h f cdd 12 mois"


# ── Conversion depuis l'API ──────────────────────────────────────────────────

REPONSE_API = {
    "id": "190QLXR",
    "intitule": "Alternance - Data Analyst (H/F)",
    "description": "<p>Vous participerez aux analyses.</p>",
    "dateCreation": "2026-07-15T09:30:00.000Z",
    "romeCode": "M1403",
    "typeContrat": "CDD",
    "entreprise": {"nom": "Acme"},
    "lieuTravail": {
        "libelle": "90 - BELFORT",
        "codePostal": "90000",
        "latitude": "47.638",
        "longitude": "6.863",
    },
}


def test_conversion_depuis_api():
    offre = depuis_reponse_api(REPONSE_API)
    assert offre.source_id == "190QLXR"
    assert offre.intitule == "Alternance - Data Analyst (H/F)"
    assert offre.entreprise == "Acme"
    assert offre.code_rome == "M1403"
    assert offre.commune == "90 - BELFORT"
    assert offre.latitude == pytest.approx(47.638)
    assert isinstance(offre.date_publication, datetime)
    assert len(offre.empreinte) == 64


def test_conversion_tolere_les_champs_absents():
    """L'API omet régulièrement entreprise, coordonnées ou description."""
    offre = depuis_reponse_api({"id": "X", "intitule": "Data Analyst"})
    assert offre.entreprise is None
    assert offre.latitude is None
    assert offre.date_publication is None
    assert offre.empreinte  # calculable malgré tout


def test_conversion_date_invalide_ne_leve_pas():
    offre = depuis_reponse_api({"id": "X", "intitule": "T", "dateCreation": "pas-une-date"})
    assert offre.date_publication is None


def test_conversion_intitule_manquant_a_un_repli():
    offre = depuis_reponse_api({"id": "X"})
    assert offre.intitule == "sans intitule"


def test_conversion_url_absente_donne_none():
    """Ni contact.urlPostulation ni origineOffre.urlOrigine : pas de lien invente."""
    offre = depuis_reponse_api({"id": "X", "intitule": "T"})
    assert offre.url is None


def test_conversion_url_privilegie_la_postulation_directe():
    offre = depuis_reponse_api(
        {
            "id": "X",
            "intitule": "T",
            "contact": {"urlPostulation": "https://employeur.example/postuler"},
            "origineOffre": {"urlOrigine": "https://candidat.francetravail.fr/offres/X"},
        }
    )
    assert offre.url == "https://employeur.example/postuler"


def test_conversion_url_repli_sur_l_origine():
    """Le cas le plus frequent : pas de portail employeur, mais la fiche existe."""
    offre = depuis_reponse_api(
        {
            "id": "X",
            "intitule": "T",
            "origineOffre": {"urlOrigine": "https://candidat.francetravail.fr/offres/X"},
        }
    )
    assert offre.url == "https://candidat.francetravail.fr/offres/X"


# ── Déduplication ────────────────────────────────────────────────────────────


def test_dedupliquer_garde_la_premiere_occurrence():
    a = Offre(source_id="1", intitule="Data Analyst", entreprise="Acme", commune="Belfort")
    b = Offre(source_id="2", intitule="DATA ANALYST", entreprise="acme", commune="BELFORT")
    c = Offre(source_id="3", intitule="Data Engineer", entreprise="Acme", commune="Belfort")

    uniques, doublons = dedupliquer([a, b, c])

    assert doublons == 1
    assert [o.source_id for o in uniques] == ["1", "3"]


def test_dedupliquer_lot_vide():
    assert dedupliquer([]) == ([], 0)


def test_dedupliquer_sans_doublon():
    offres = [Offre(source_id=str(i), intitule=f"Poste {i}") for i in range(5)]
    uniques, doublons = dedupliquer(offres)
    assert doublons == 0
    assert len(uniques) == 5
