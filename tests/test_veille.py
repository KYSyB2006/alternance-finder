"""Tests de l'agent de veille.

L'agent décide comment dépenser un quota limité. Une erreur ici ne se voit pas
tout de suite : elle se traduit par un corpus qui grossit moins vite, sans que
rien ne signale que le budget a été gaspillé. Les tests portent donc sur les
trois règles annoncées — exploiter, explorer, oublier la récence — et sur leur
arbitrage, plutôt que sur la mécanique de tri.
"""

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from agents.veille import (  # noqa: E402
    EtatRequete,
    ModeRecompense,
    choisir_mode,
    cle_requete,
    construire_etats,
    grille_candidates,
    planifier,
)

MAINTENANT = datetime(2026, 7, 31, 12, 0, tzinfo=timezone.utc)


def req(mots, rome="M1403"):
    return {"code_rome": rome, "mots_cles": mots, "departement": None, "publiee_depuis": 31}


def hist(requete, neuves=0, cout=1, essais=1, pertinentes=0, qualifies=0, il_y_a_h=100):
    return {
        "requete": requete,
        "nb_essais": essais,
        "cout_total": cout,
        "neuves_total": neuves,
        "pertinentes_total": pertinentes,
        "essais_qualifies": qualifies,
        "dernier_essai": MAINTENANT - timedelta(hours=il_y_a_h),
    }


# ── Identité des requêtes ────────────────────────────────────────────────────


def test_cle_independante_de_l_ordre_des_champs():
    """Sans cela, la même requête aurait deux historiques distincts."""
    assert cle_requete({"a": 1, "b": 2}) == cle_requete({"b": 2, "a": 1})


def test_cle_ignore_les_champs_absents():
    """Un champ à None n'est pas envoyé à l'API : il ne distingue pas la requête."""
    assert cle_requete({"a": 1, "b": None}) == cle_requete({"a": 1})


def test_cles_differentes_pour_requetes_differentes():
    assert cle_requete({"a": 1}) != cle_requete({"a": 2})


# ── Exploitation ─────────────────────────────────────────────────────────────


def test_les_meilleurs_rendements_passent_devant():
    candidates = [req("data"), req("ia"), req("web")]
    historique = [
        hist(req("data"), neuves=10, cout=2),  # 5.0
        hist(req("ia"), neuves=2, cout=2),  # 1.0
        hist(req("web"), neuves=40, cout=2),  # 20.0
    ]

    plan = planifier(candidates, historique, budget=2, part_exploration=0.0, maintenant=MAINTENANT)

    assert [e.requete["mots_cles"] for e in plan.exploitation] == ["web", "data"]


def test_rendement_rapporte_au_cout_pas_au_volume():
    """Une requête qui rapporte beaucoup en consommant beaucoup n'est pas bonne.

    C'est tout l'intérêt de raisonner par appel : le quota est la ressource
    rare, pas le nombre d'offres.
    """
    candidates = [req("chere"), req("efficace")]
    historique = [
        hist(req("chere"), neuves=100, cout=50),  # 2.0
        hist(req("efficace"), neuves=30, cout=3),  # 10.0
    ]

    plan = planifier(candidates, historique, budget=1, part_exploration=0.0, maintenant=MAINTENANT)

    assert plan.exploitation[0].requete["mots_cles"] == "efficace"


def test_budget_respecte():
    candidates = [req(f"m{i}") for i in range(20)]
    historique = [hist(req(f"m{i}"), neuves=i) for i in range(20)]

    plan = planifier(candidates, historique, budget=5, maintenant=MAINTENANT)

    assert len(plan.requetes) == 5


def test_budget_nul_refuse():
    with pytest.raises(ValueError, match="budget"):
        planifier([req("a")], [], budget=0)


def test_part_exploration_hors_bornes_refusee():
    with pytest.raises(ValueError, match="part_exploration"):
        planifier([req("a")], [], budget=1, part_exploration=1.5)


# ── Exploration ──────────────────────────────────────────────────────────────


def test_les_requetes_jamais_lancees_ont_une_place_reservee():
    """Sans réserve, une requête au bon départ monopoliserait tout le budget.

    L'agent resterait alors prisonnier de ses premiers tirages, sans jamais
    découvrir qu'une autre requête faisait mieux.
    """
    candidates = [req("connue"), req("neuve1"), req("neuve2")]
    historique = [hist(req("connue"), neuves=1000, cout=1)]

    plan = planifier(candidates, historique, budget=3, part_exploration=0.34, maintenant=MAINTENANT)

    assert len(plan.exploration) >= 1
    assert all(e.jamais_lancee for e in plan.exploration)


def test_exploration_meme_avec_un_budget_de_un():
    """Arrondi au supérieur : ne jamais explorer serait un cas absorbant."""
    plan = planifier(
        [req("a"), req("neuve")],
        [hist(req("a"), neuves=99)],
        budget=1,
        part_exploration=0.3,
        maintenant=MAINTENANT,
    )
    assert len(plan.exploration) == 1


def test_exploration_nulle_si_demandee():
    plan = planifier(
        [req("a"), req("neuve")],
        [hist(req("a"), neuves=99)],
        budget=1,
        part_exploration=0.0,
        maintenant=MAINTENANT,
    )
    assert plan.exploration == []


def test_budget_non_gaspille_si_peu_de_requetes_connues():
    """La part d'exploitation inutilisée revient à l'exploration.

    Au premier cycle, l'historique est vide : réserver 70 % du budget à une
    exploitation qui n'a rien à exploiter reviendrait à ne lancer presque
    aucune requête.
    """
    candidates = [req(f"m{i}") for i in range(10)]

    plan = planifier(candidates, [], budget=6, maintenant=MAINTENANT)

    assert len(plan.requetes) == 6
    assert len(plan.exploration) == 6


def test_exploration_ordonnee_de_facon_stable():
    """Sinon le plan dépendrait de l'ordre de la liste de candidates."""
    candidates = [req("c"), req("a"), req("b")]
    a = planifier(candidates, [], budget=2, maintenant=MAINTENANT)
    b = planifier(list(reversed(candidates)), [], budget=2, maintenant=MAINTENANT)
    assert [e.cle for e in a.exploration] == [e.cle for e in b.exploration]


# ── Récence ──────────────────────────────────────────────────────────────────


def test_une_requete_juste_lancee_est_penalisee():
    """Ré-interroger un segment inchangé ne rapporte que des doublons."""
    candidates = [req("recente"), req("ancienne")]
    historique = [
        hist(req("recente"), neuves=100, cout=1, il_y_a_h=0.5),
        hist(req("ancienne"), neuves=10, cout=1, il_y_a_h=200),
    ]

    plan = planifier(
        candidates,
        historique,
        budget=1,
        part_exploration=0.0,
        fenetre_heures=24,
        maintenant=MAINTENANT,
    )

    assert plan.exploitation[0].requete["mots_cles"] == "ancienne"


def test_la_penalite_s_estompe_avec_le_temps():
    """Décote progressive, pas effet de seuil.

    Un seuil binaire mettrait deux requêtes lancées à une minute d'intervalle
    de part et d'autre d'une frontière arbitraire.
    """
    etat = EtatRequete(cle="x", requete={}, dernier_essai=MAINTENANT - timedelta(hours=6))
    assert etat.facteur_fraicheur(MAINTENANT, 24) == pytest.approx(0.25)

    etat_vieux = EtatRequete(cle="x", requete={}, dernier_essai=MAINTENANT - timedelta(hours=48))
    assert etat_vieux.facteur_fraicheur(MAINTENANT, 24) == 1.0


def test_requete_jamais_lancee_non_penalisee():
    assert EtatRequete(cle="x", requete={}).facteur_fraicheur(MAINTENANT, 24) == 1.0


def test_horodatage_naif_traite_comme_utc():
    """Certains pilotes renvoient un horodatage sans fuseau.

    Le soustraire d'un datetime conscient leverait une TypeError au moment de
    planifier, c'est-a-dire en production et pas en test.
    """
    etat = EtatRequete(cle="x", requete={}, dernier_essai=datetime(2026, 7, 31, 6, 0))
    assert etat.facteur_fraicheur(MAINTENANT, 24) == pytest.approx(0.25)


# ── Choix de la récompense ───────────────────────────────────────────────────


def test_repli_sur_les_offres_neuves_sans_qualification():
    """Tant que rien n'est qualifié, `pertinentes` vaut zéro partout.

    Récompenser dessus classerait toutes les requêtes ex aequo, et l'agent
    choisirait au hasard en croyant optimiser.
    """
    etats = construire_etats([req("a")], [hist(req("a"), neuves=5, qualifies=0)])
    assert choisir_mode(etats) is ModeRecompense.NEUVES


def test_pertinence_des_qu_une_qualification_existe():
    etats = construire_etats([req("a")], [hist(req("a"), neuves=5, pertinentes=2, qualifies=1)])
    assert choisir_mode(etats) is ModeRecompense.PERTINENCE


def test_zero_pertinent_apres_qualification_reste_en_mode_pertinence():
    """« Qualifié, rien de pertinent » n'est pas « jamais qualifié ».

    Confondre les deux ferait retomber l'agent sur les offres neuves alors que
    l'information dont il a besoin existe — c'est le defaut que la distinction
    NULL / 0 en base sert justement a eviter.
    """
    etats = construire_etats([req("a")], [hist(req("a"), neuves=5, pertinentes=0, qualifies=3)])
    assert choisir_mode(etats) is ModeRecompense.PERTINENCE


def test_le_mode_retenu_est_expose_dans_le_plan():
    """Comparer deux cycles evalues sur des recompenses differentes n'a pas de sens."""
    plan = planifier([req("a")], [hist(req("a"), neuves=5)], budget=1, maintenant=MAINTENANT)
    assert plan.mode in (ModeRecompense.NEUVES, ModeRecompense.PERTINENCE)
    assert plan.mode.value in str(plan)


def test_recompense_sur_la_pertinence_change_le_classement():
    """Beaucoup d'offres neuves mais peu de pertinentes ne vaut pas mieux."""
    candidates = [req("volume"), req("qualite")]
    historique = [
        hist(req("volume"), neuves=100, pertinentes=1, qualifies=1, cout=1),
        hist(req("qualite"), neuves=10, pertinentes=9, qualifies=1, cout=1),
    ]

    plan = planifier(candidates, historique, budget=1, part_exploration=0.0, maintenant=MAINTENANT)

    assert plan.mode is ModeRecompense.PERTINENCE
    assert plan.exploitation[0].requete["mots_cles"] == "qualite"


# ── États ────────────────────────────────────────────────────────────────────


def test_candidate_absente_de_l_historique_est_neuve():
    (etat,) = construire_etats([req("jamais")], [])
    assert etat.jamais_lancee is True
    assert etat.rendement(ModeRecompense.NEUVES) == 0.0


def test_cout_nul_ne_divise_pas_par_zero():
    etat = EtatRequete(cle="x", requete={}, nb_essais=1, cout_total=0, neuves_total=5)
    assert etat.rendement(ModeRecompense.NEUVES) == 0.0


def test_historique_etranger_aux_candidates_ignore():
    """L'espace de requêtes peut changer entre deux versions du code."""
    etats = construire_etats([req("a")], [hist(req("disparue"), neuves=99)])
    assert len(etats) == 1
    assert etats[0].jamais_lancee is True


# ── Grille de candidates ─────────────────────────────────────────────────────


def test_grille_produit_le_produit_cartesien():
    grille = grille_candidates(["M1403", "M1805"], ["data", "ia"], ["90", "25"])
    assert len(grille) == 8


def test_grille_sans_departement():
    grille = grille_candidates(["M1403"], ["data"])
    assert len(grille) == 1
    assert grille[0]["departement"] is None


def test_grille_reste_de_taille_raisonnable():
    """Quelques centaines de bras, pas des millions.

    Un espace trop vaste rendrait tout historique inexploitable : chaque
    requête ne serait jamais lancée deux fois, et son rendement jamais
    estimable.
    """
    grille = grille_candidates(
        [f"M{i}" for i in range(10)],
        ["data", "donnees", "analyste", "ia", "statistiques"],
        ["90", "25", "21", "70"],
    )
    assert len(grille) == 200


def test_exploration_dispersee_sur_la_grille():
    """L'exploration ne doit pas epuiser un code ROME avant de passer au suivant.

    Constate a l'execution : un tri alphabetique groupait les requetes par
    code, et l'agent ne piochait que des H1206 pendant des dizaines de cycles.
    Il aurait fallu attendre longtemps avant de savoir quoi que ce soit du
    reste de l'espace.
    """
    candidates = grille_candidates(
        ["M1403", "M1805", "M1806", "H1206"],
        ["data", "developpeur", "statistiques"],
        [None, "90", "25"],
    )
    plan = planifier(candidates, [], budget=8, maintenant=MAINTENANT)

    codes = {e.requete["code_rome"] for e in plan.exploration}
    assert len(codes) >= 3, f"exploration concentree sur {codes}"


def test_exploration_reste_reproductible():
    """Le melange est a graine fixe : rejouer un cycle doit donner le meme plan."""
    candidates = grille_candidates(["M1403", "M1805"], ["a", "b", "c"], [None, "90"])
    a = planifier(candidates, [], budget=5, maintenant=MAINTENANT)
    b = planifier(list(reversed(candidates)), [], budget=5, maintenant=MAINTENANT)
    assert [e.cle for e in a.exploration] == [e.cle for e in b.exploration]
