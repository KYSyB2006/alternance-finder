"""Tests de l'extraction par règles et du filtrage dur.

Les cas couverts sont tirés de formulations réelles d'offres d'alternance. Le
principe testé en priorité : **une information non extraite ne doit jamais
disqualifier une offre**, sauf pour le marqueur d'alternance lui-même.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from recherche.filtres import (  # noqa: E402
    Contraintes,
    CriteresOffre,
    Rythme,
    extraire_criteres,
    satisfait,
)

# ── Détection d'alternance ───────────────────────────────────────────────────


@pytest.mark.parametrize(
    "texte",
    [
        "Alternance Data Analyst",
        "ALTERNANT data (H/F)",
        "Contrat d'apprentissage - Analyste",
        "Apprenti développeur",
        "Recherche alternante en informatique",
    ],
)
def test_detecte_l_alternance(texte):
    assert extraire_criteres(texte).est_alternance


@pytest.mark.parametrize(
    "texte",
    [
        "Data Analyst confirmé",
        "CDI Analyste décisionnel",
        "Stage de fin d'études",
    ],
)
def test_ne_detecte_pas_l_alternance(texte):
    assert not extraire_criteres(texte).est_alternance


# ── Rythme ───────────────────────────────────────────────────────────────────


def test_rythme_apprentissage():
    c = extraire_criteres("Alternance", "Contrat d'apprentissage de 24 mois")
    assert c.rythme is Rythme.APPRENTISSAGE


def test_rythme_professionnalisation():
    c = extraire_criteres("Alternance", "Contrat de professionnalisation")
    assert c.rythme is Rythme.PROFESSIONNALISATION


def test_rythme_indetermine_si_les_deux_sont_cites():
    """« Apprentissage ou professionnalisation » accepte les deux : ne pas trancher.

    Choisir arbitrairement écarterait l'offre à tort dans un cas sur deux.
    """
    c = extraire_criteres("Alternance", "Contrat d'apprentissage ou de professionnalisation")
    assert c.rythme is None


def test_rythme_absent():
    assert extraire_criteres("Alternance Data Analyst").rythme is None


# ── Niveau d'études ──────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "texte,attendu",
    [
        ("Profil Bac+3 recherché", 3),
        ("bac + 5 minimum", 5),
        ("Niveau bac plus 2", 2),
        ("Étudiant en Master", 5),
        ("Formation Licence professionnelle", 3),
        ("Titulaire d'un BTS", 2),
        ("École d'ingénieur", 5),
        ("Bachelor en informatique", 3),
    ],
)
def test_extrait_le_niveau(texte, attendu):
    assert extraire_criteres("Alternance", texte).niveau_requis == attendu


def test_bac_plus_prime_sur_le_diplome():
    """Formulation explicite plus fiable qu'un nom de diplôme."""
    assert extraire_criteres("A", "Bac+5, type master").niveau_requis == 5


def test_plusieurs_diplomes_retient_le_plus_bas():
    """« BTS, DUT ou licence » : le seuil d'accès réel est le plus bas."""
    assert extraire_criteres("A", "BTS, DUT ou licence acceptés").niveau_requis == 2


def test_niveau_absent():
    assert extraire_criteres("Alternance Data Analyst").niveau_requis is None


# ── Rythme hebdomadaire et département ───────────────────────────────────────


def test_jours_par_semaine():
    assert extraire_criteres("A", "Présence 3 jours par semaine").jours_entreprise == 3


def test_jours_aberrants_ignores():
    assert extraire_criteres("A", "12 jours par semaine").jours_entreprise is None


@pytest.mark.parametrize(
    "commune,attendu",
    [
        ("90 - BELFORT", "90"),
        ("75 - PARIS 15", "75"),
        ("Besançon (25)", "25"),
        ("Sans code", None),
        ("", None),
    ],
)
def test_extrait_le_departement(commune, attendu):
    assert extraire_criteres("A", None, commune).departement == attendu


# ── Contraintes ──────────────────────────────────────────────────────────────


def test_contraintes_vides_par_defaut():
    """Aucun filtrage implicite : écarter sans demande explicite serait un piège."""
    assert Contraintes().est_vide()


def test_contraintes_non_vides():
    assert not Contraintes(alternance_uniquement=True).est_vide()
    assert not Contraintes(niveau_maximum=3).est_vide()
    assert not Contraintes(departements=frozenset({"90"})).est_vide()


# ── Filtrage ─────────────────────────────────────────────────────────────────


def test_sans_contrainte_tout_passe():
    assert satisfait(CriteresOffre(), Contraintes())


def test_alternance_uniquement_ecarte_les_autres():
    assert not satisfait(
        CriteresOffre(est_alternance=False), Contraintes(alternance_uniquement=True)
    )
    assert satisfait(CriteresOffre(est_alternance=True), Contraintes(alternance_uniquement=True))


def test_rythme_incompatible_ecarte():
    criteres = CriteresOffre(est_alternance=True, rythme=Rythme.APPRENTISSAGE)
    assert not satisfait(criteres, Contraintes(rythme=Rythme.PROFESSIONNALISATION))


def test_rythme_inconnu_ne_disqualifie_pas():
    """On ne peut pas écarter sur une lecture qu'on n'a pas su faire."""
    criteres = CriteresOffre(est_alternance=True, rythme=None)
    assert satisfait(criteres, Contraintes(rythme=Rythme.APPRENTISSAGE))


def test_niveau_trop_eleve_ecarte():
    assert not satisfait(CriteresOffre(niveau_requis=5), Contraintes(niveau_maximum=3))


def test_niveau_inferieur_ou_egal_accepte():
    assert satisfait(CriteresOffre(niveau_requis=3), Contraintes(niveau_maximum=3))
    assert satisfait(CriteresOffre(niveau_requis=2), Contraintes(niveau_maximum=3))


def test_niveau_inconnu_ne_disqualifie_pas():
    assert satisfait(CriteresOffre(niveau_requis=None), Contraintes(niveau_maximum=3))


def test_departement_hors_zone_ecarte():
    assert not satisfait(
        CriteresOffre(departement="75"), Contraintes(departements=frozenset({"90", "25"}))
    )


def test_departement_dans_la_zone_accepte():
    assert satisfait(
        CriteresOffre(departement="90"), Contraintes(departements=frozenset({"90", "25"}))
    )


def test_departement_inconnu_ne_disqualifie_pas():
    assert satisfait(CriteresOffre(departement=None), Contraintes(departements=frozenset({"90"})))


def test_contraintes_cumulees():
    criteres = CriteresOffre(
        est_alternance=True, rythme=Rythme.APPRENTISSAGE, niveau_requis=3, departement="90"
    )
    compatibles = Contraintes(
        alternance_uniquement=True,
        rythme=Rythme.APPRENTISSAGE,
        niveau_maximum=3,
        departements=frozenset({"90"}),
    )
    assert satisfait(criteres, compatibles)

    une_seule_incompatible = Contraintes(
        alternance_uniquement=True,
        rythme=Rythme.APPRENTISSAGE,
        niveau_maximum=3,
        departements=frozenset({"75"}),
    )
    assert not satisfait(criteres, une_seule_incompatible)


# ── Chaîne complète d'extraction ─────────────────────────────────────────────


def test_extraction_sur_une_offre_realiste():
    criteres = extraire_criteres(
        intitule="Alternance - Data Analyst (H/F)",
        description="Dans le cadre d'un contrat d'apprentissage de 24 mois, "
        "nous recherchons un profil Bac+3 en informatique. "
        "Présence 4 jours par semaine en entreprise.",
        commune="90 - BELFORT",
    )
    assert criteres.est_alternance
    assert criteres.rythme is Rythme.APPRENTISSAGE
    assert criteres.niveau_requis == 3
    assert criteres.jours_entreprise == 4
    assert criteres.departement == "90"
    assert "apprentissage" in criteres.resume()
    assert "bac+3" in criteres.resume()


def test_resume_sans_critere():
    assert "non determines" in CriteresOffre().resume()


def test_extraction_tolere_les_champs_vides():
    criteres = extraire_criteres(None, None, None)
    assert not criteres.est_alternance
    assert criteres.niveau_requis is None


# ── Alternance : les deux contrats, pas seulement le mot ─────────────────────
#
# L'alternance recouvre en droit l'apprentissage et la professionnalisation.
# La detection ne cherchait que « alternance » et « apprenti* » : une offre en
# contrat de professionnalisation etait donc ecartee par --alternance, alors
# que le module lui attribuait bien le rythme PROFESSIONNALISATION. Le filtre
# contredisait sa propre extraction et supprimait en silence une categorie
# entiere de contrats.


@pytest.mark.parametrize(
    "intitule",
    [
        "Contrat de professionnalisation - Data Analyst",
        "Data Analyst en professionnalisation",
        "Contrat pro Data Analyst",
        "Alternance - Data Analyst",
        "Apprentissage - Data Analyst",
        "Apprenti data analyst",
        "Alternant(e) charge d'etudes",
    ],
)
def test_offres_d_alternance_reconnues(intitule):
    assert extraire_criteres(intitule).est_alternance is True


@pytest.mark.parametrize(
    "intitule",
    [
        "CDI Data Analyst temps plein",
        "Data Analyst confirme",
        "Stage Data Analyst 6 mois",
    ],
)
def test_offres_hors_alternance_non_reconnues(intitule):
    assert extraire_criteres(intitule).est_alternance is False


def test_rythme_detecte_implique_alternance():
    """Invariant de coherence interne : les deux champs ne peuvent se contredire.

    Attribuer un rythme d'alternance tout en repondant « ce n'est pas de
    l'alternance » est un etat incoherent, et c'est exactement celui qui
    filtrait a tort les contrats de professionnalisation.
    """
    for intitule in (
        "Contrat de professionnalisation - Data Analyst",
        "Apprentissage - Data Analyst",
        "Data Analyst en contrat pro",
    ):
        criteres = extraire_criteres(intitule)
        if criteres.rythme is not None:
            assert criteres.est_alternance is True


def test_professionnalisation_passe_le_filtre_alternance():
    """Le cas d'usage direct : chercher une alternance ne doit pas perdre ces offres."""
    criteres = extraire_criteres("Contrat de professionnalisation - Data Analyst")
    assert satisfait(criteres, Contraintes(alternance_uniquement=True)) is True


def test_professionnalisation_compatible_avec_son_rythme():
    criteres = extraire_criteres("Contrat de professionnalisation - Data Analyst")
    assert satisfait(criteres, Contraintes(rythme=Rythme.PROFESSIONNALISATION)) is True
    assert satisfait(criteres, Contraintes(rythme=Rythme.APPRENTISSAGE)) is False


def test_mention_des_deux_rythmes_reste_de_l_alternance():
    """Sans rythme tranche, le mot « alternance » suffit encore a conclure.

    Les deux rythmes cites laissent `rythme` a None — l'offre accepte les deux,
    et trancher l'ecarterait a tort dans un cas sur deux. La reconnaissance de
    l'alternance ne doit pas dependre de cette indecision.
    """
    criteres = extraire_criteres("Alternance : apprentissage ou professionnalisation")
    assert criteres.rythme is None
    assert criteres.est_alternance is True


def test_alternance_seule_ne_designe_aucun_rythme_precis():
    """« Alternance » est le terme generique : il ne designe pas un contrat.

    Le laisser a None est ce qui permet a l'offre de satisfaire une contrainte
    de rythme quelconque, conformement a la regle « une information absente ne
    disqualifie pas ».
    """
    criteres = extraire_criteres("Alternance - Data Analyst")
    assert criteres.rythme is None
    assert criteres.est_alternance is True
    assert satisfait(criteres, Contraintes(rythme=Rythme.APPRENTISSAGE)) is True
    assert satisfait(criteres, Contraintes(rythme=Rythme.PROFESSIONNALISATION)) is True
