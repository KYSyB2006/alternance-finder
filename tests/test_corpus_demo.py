"""Tests du corpus de démonstration.

Ce corpus n'est pas un simple jeu d'essai : c'est le seul moyen d'éprouver la
chaîne complète sans identifiants d'API, et c'est donc lui que verra quiconque
découvre le projet. Deux choses doivent tenir.

D'abord les quinze offres écrites à la main, qui portent les cas
pédagogiques — republication à dédupliquer, offres hors alternance, métier sans
rapport. Le complément généré ne doit ni les remplacer ni les masquer.

Ensuite les proportions de champs manquants. Un dixième sans description, un
tiers sans niveau : ce n'est pas de la négligence, c'est ce qui déclenche
l'abstention de l'agent de qualification. Un corpus trop propre le ferait
paraître plus décidé qu'il ne le sera, et le réglage d'abstention deviendrait
indémontrable — ce qui était le cas avant l'ajout du volume.
"""

import sys
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE / "src"))
sys.path.insert(0, str(RACINE / "scripts"))

from corpus_demo import OFFRES, construire, generer  # noqa: E402

from collecte.normalisation import dedupliquer, depuis_reponse_api  # noqa: E402

# ── Le corpus écrit à la main reste intact ───────────────────────────────────


def test_les_offres_ecrites_a_la_main_viennent_en_premier():
    """Elles doivent rester identifiables, et le générateur ne peut pas s'y glisser."""
    brutes = construire(50)
    for i, (intitule, *_) in enumerate(OFFRES):
        assert brutes[i]["intitule"] == intitule


def test_le_volume_s_ajoute_sans_rien_retirer():
    assert len(construire(0)) == len(OFFRES)
    assert len(construire(100)) == len(OFFRES) + 100


def test_le_doublon_delibere_survit_au_volume():
    """La republication à dédupliquer est la démonstration principale.

    Si le générateur la noyait ou la faisait diverger, la déduplication ne
    serait plus démontrée — et c'est l'invariant sur lequel repose la qualité
    de tout le corpus.
    """
    offres, doublons = dedupliquer([depuis_reponse_api(b) for b in construire(200)])
    assert doublons >= 1


# ── Reproductibilité ─────────────────────────────────────────────────────────


def test_deterministe_a_graine_egale():
    """Sans cela, deux exécutions donneraient des mesures différentes sans
    qu'une seule ligne de code ait changé."""
    assert generer(60) == generer(60)


def test_graines_differentes_donnent_des_corpus_differents():
    assert generer(60, graine=1) != generer(60, graine=2)


# ── Le volume demandé est réellement atteint ─────────────────────────────────


def test_aucune_collision_d_empreinte_dans_le_volume():
    """Deux offres du même métier, même entreprise, même ville seraient
    dédupliquées — et le volume demandé ne serait jamais atteint.

    C'est la raison de la référence numérique ajoutée aux intitulés générés.
    """
    offres = generer(200)
    from collecte.normalisation import calculer_empreinte

    empreintes = {calculer_empreinte(i, e, lieu) for i, _, lieu, _, _, e in offres}
    assert len(empreintes) == len(offres)


@pytest.mark.parametrize("volume", [1, 10, 200])
def test_le_nombre_demande_est_produit(volume):
    assert len(generer(volume)) == volume


def test_volume_nul():
    assert generer(0) == []


# ── Champs manquants : ce qui doit déclencher l'abstention ───────────────────


def test_une_part_des_offres_n_a_pas_de_description():
    """Les annonces reelles sont souvent incompletes.

    Sans ce cas, l'agent de qualification ne rencontrerait jamais de raison de
    s'abstenir, et son reglage resterait indemontrable.
    """
    offres = generer(200)
    sans_description = sum(1 for o in offres if o[1] is None)
    assert 5 <= sans_description <= 40, f"{sans_description} sur 200"


def test_une_part_des_offres_omet_le_niveau():
    offres = generer(200)
    sans_niveau = sum(1 for o in offres if o[1] and "Bac+" not in o[1])
    assert sans_niveau >= 20, f"{sans_niveau} sur 200"


def test_la_description_absente_ne_devient_pas_du_html_vide():
    """`<p>None</p>` serait pire qu'une absence : l'encodeur y verrait un mot."""
    brutes = construire(200)
    for brute in brutes:
        assert brute["description"] is None or "None" not in brute["description"]


# ── Réalisme minimal ─────────────────────────────────────────────────────────


def test_toutes_les_offres_generees_sont_de_l_alternance():
    """Le corpus ecrit a la main fournit deja les contre-exemples.

    En ajouter d'autres au hasard brouillerait la lecture : on ne saurait plus
    si une offre ecartee l'a ete pour la bonne raison.
    """
    from recherche.filtres import extraire_criteres

    for intitule, description, lieu, *_ in generer(100):
        criteres = extraire_criteres(intitule, description, lieu)
        assert criteres.est_alternance, f"« {intitule} » non reconnue comme alternance"


def test_les_lieux_sont_exploitables_par_le_filtre():
    """Un departement non extractible rendrait le filtre de zone indemontrable."""
    from recherche.filtres import extraire_criteres

    for intitule, description, lieu, *_ in generer(60):
        assert extraire_criteres(intitule, description, lieu).departement is not None


def test_plusieurs_metiers_et_plusieurs_zones():
    """Un corpus uniforme ne distinguerait aucun systeme de recherche."""
    offres = generer(100)
    assert len({o[3] for o in offres}) >= 3  # codes ROME
    assert len({o[2] for o in offres}) >= 5  # lieux
    assert len({o[5] for o in offres}) >= 5  # entreprises


# ── URL de candidature : ni absente partout, ni presente partout ─────────────
#
# Un corpus de demo ou chaque offre a une URL laisserait croire que le bouton
# « Postuler » est toujours pose sur du vrai. Un corpus ou aucune n'en a
# rendrait le bouton indemontrable via `scripts/demo.py` — exactement le
# defaut observe : la demo tournait sur ce corpus et le bouton n'apparaissait
# jamais, pour une raison entierement etrangere au code de recherche.


def test_une_partie_des_offres_de_demo_porte_une_url():
    brutes = construire(200)
    avec_url = sum(1 for b in brutes if b.get("origineOffre", {}).get("urlOrigine"))
    assert 0 < avec_url < len(brutes), (
        f"{avec_url} sur {len(brutes)} : le bouton Postuler doit etre demontrable "
        "et son absence aussi"
    )


def test_l_url_de_demo_traverse_la_normalisation():
    """Le format doit rester celui de `depuis_reponse_api` : `origineOffre.urlOrigine`.

    Reutiliser ce chemin plutot qu'un champ `url` direct evite un deuxieme
    endroit ou l'extraction pourrait diverger de ce qui arrive d'un vrai appel
    France Travail.
    """
    brutes = construire(20)
    offres = [depuis_reponse_api(b) for b in brutes]
    avec_url = [o for o in offres if o.url is not None]
    sans_url = [o for o in offres if o.url is None]

    assert avec_url, "aucune offre de demo n'expose d'URL de candidature"
    assert sans_url, "toutes les offres de demo ont une URL : le cas absent n'est plus demontre"
    for offre in avec_url:
        assert offre.url.startswith("https://example.com/"), offre.url
