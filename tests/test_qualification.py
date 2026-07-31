"""Tests de l'agent de qualification et de sa mesure.

L'abstention est la propriété qui distingue cet agent d'un classifieur binaire.
Les tests portent donc d'abord sur elle : quand elle se déclenche, quand elle
ne doit pas, et comment elle est rapportée — un agent qui s'abstient partout
affiche un accord parfait sur zéro décision.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from agents.qualification import (  # noqa: E402
    DepotQualifications,
    JugeRegles,
    Profil,
    Qualification,
    Verdict,
    qualifier_lot,
)
from evaluation.qualite_agent import (  # noqa: E402
    avertissements,
    comparer_juges,
    mesurer,
)
from recherche.filtres import Rythme  # noqa: E402

PROFIL = Profil(niveau_actuel=3, departements=frozenset({"90", "25"}))


def offre(
    identifiant=1, intitule="Alternance Data Analyst", description=None, commune="90 - BELFORT"
):
    return {"id": identifiant, "intitule": intitule, "description": description, "commune": commune}


# ── Trois issues, pas deux ───────────────────────────────────────────────────


def test_offre_conforme_retenue():
    q = JugeRegles().juger(offre(description="Alternance, profil bac+3, apprentissage"), PROFIL)
    assert q.verdict is Verdict.RETENUE


def test_offre_hors_alternance_ecartee():
    q = JugeRegles().juger(offre(intitule="CDI Data Analyst senior"), PROFIL)
    assert q.verdict is Verdict.ECARTEE
    assert "alternance" in q.justification


def test_offre_hors_zone_ecartee():
    q = JugeRegles().juger(offre(commune="69 - LYON 03", description="bac+3"), PROFIL)
    assert q.verdict is Verdict.ECARTEE
    assert "69" in q.justification


def test_niveau_tres_superieur_ecarte():
    q = JugeRegles().juger(offre(description="Profil bac+5 exige, alternance"), PROFIL)
    assert q.verdict is Verdict.ECARTEE
    assert "bac+5" in q.justification


def test_niveau_legerement_superieur_tolere():
    """Un bac+3 peut viser un bac+4 : la marge evite un rejet mecanique."""
    q = JugeRegles().juger(offre(description="Alternance bac+4, apprentissage"), PROFIL)
    assert q.verdict is not Verdict.ECARTEE


# ── L'abstention ─────────────────────────────────────────────────────────────


def test_abstention_quand_trop_d_informations_manquent():
    """Trancher sur ce qu'on n'a pas lu produit une reponse sans valeur.

    Ici ni le niveau, ni le lieu, ni le rythme ne sont identifiables : le
    verdict serait une invention.
    """
    juge = JugeRegles(tolerance_incertitude=1)
    profil = Profil(
        niveau_actuel=3, departements=frozenset({"90"}), rythme_souhaite=Rythme.APPRENTISSAGE
    )

    q = juge.juger(offre(intitule="Alternance", description=None, commune=None), profil)

    assert q.verdict is Verdict.A_REVOIR
    assert q.abstention is True


def test_pas_d_abstention_gratuite():
    """S'abstenir sans que l'information manquante soit decisive coute autant
    qu'une erreur : cela renvoie le travail a l'humain pour rien.

    Sans contrainte de zone ni de rythme, ne pas connaitre le departement n'a
    aucune consequence.
    """
    profil_large = Profil(niveau_actuel=3)  # aucune contrainte de zone ni rythme
    q = JugeRegles().juger(offre(commune=None, description="Alternance bac+3"), profil_large)
    assert q.verdict is Verdict.RETENUE


def test_un_motif_d_ecart_etabli_l_emporte_sur_l_incertitude():
    """Savoir qu'une offre ne convient pas est une information.

    S'abstenir parce que d'autres champs manquent reviendrait a ignorer ce
    qu'on sait deja.
    """
    juge = JugeRegles(tolerance_incertitude=0)
    q = juge.juger(offre(intitule="CDI Ingenieur", commune=None, description=None), PROFIL)
    assert q.verdict is Verdict.ECARTEE


def test_tolerance_reglable():
    """A tolerance nulle, l'agent tranche beaucoup moins."""
    o = offre(description="Alternance chez nous", commune="90 - BELFORT")
    assert JugeRegles(tolerance_incertitude=0).juger(o, PROFIL).verdict is Verdict.A_REVOIR
    assert JugeRegles(tolerance_incertitude=2).juger(o, PROFIL).verdict is Verdict.RETENUE


# ── Justification ────────────────────────────────────────────────────────────


def test_chaque_verdict_est_justifie():
    """Un verdict sans justification n'est pas contestable, donc pas verifiable."""
    for o in [
        offre(),
        offre(intitule="CDI Data"),
        offre(intitule="Alternance", description=None, commune=None),
    ]:
        q = JugeRegles(tolerance_incertitude=0).juger(o, PROFIL)
        assert q.justification.strip()


def test_les_criteres_lus_sont_conserves():
    """Permet de comprendre un verdict sans relire l'offre."""
    q = JugeRegles().juger(offre(description="Alternance bac+3 en apprentissage"), PROFIL)
    assert q.criteres["niveau_requis"] == 3
    assert q.criteres["departement"] == "90"
    assert q.criteres["est_alternance"] is True


def test_le_modele_est_consigne():
    """Deux juges donnent des verdicts incomparables : il faut savoir lequel."""
    q = JugeRegles(tolerance_incertitude=2).juger(offre(), PROFIL)
    assert "regles" in q.modele and "2" in q.modele


def test_qualifier_lot_preserve_l_ordre():
    offres = [offre(1), offre(2, intitule="CDI"), offre(3)]
    resultats = qualifier_lot(JugeRegles(), offres, PROFIL)
    assert [q.offre_id for q in resultats] == [1, 2, 3]


# ── Mesure : deux chiffres qui ne se confondent pas ──────────────────────────


def qualif(identifiant, verdict):
    return Qualification(offre_id=identifiant, verdict=verdict, justification="x")


def test_accord_calcule_sur_les_seuls_cas_tranches():
    quals = [
        qualif(1, Verdict.RETENUE),  # attendu True  -> juste
        qualif(2, Verdict.ECARTEE),  # attendu False -> juste
        qualif(3, Verdict.A_REVOIR),  # abstention
        qualif(4, Verdict.RETENUE),  # attendu False -> faux retenu
    ]
    annotations = {"q": {1: True, 2: False, 3: True, 4: False}}

    bilan = mesurer(quals, annotations)

    assert bilan.tranches == 3
    assert bilan.justes == 2
    assert bilan.accord == pytest.approx(2 / 3)
    assert bilan.abstention == pytest.approx(1 / 4)


def test_abstention_et_accord_ne_sont_pas_fusionnes():
    """Une exactitude unique effacerait l'arbitrage qui nous interesse.

    Le cahier des charges est explicite : 95 % d'accord avec 30 % d'abstention
    vaut mieux que 78 % sans abstention. Une moyenne ponderee les rendrait
    indiscernables.
    """
    prudent = mesurer(
        [qualif(i, Verdict.RETENUE) for i in range(1, 8)]
        + [qualif(i, Verdict.A_REVOIR) for i in range(8, 11)],
        {"q": dict.fromkeys(range(1, 11), True)},
    )
    assert prudent.accord == 1.0
    assert prudent.abstention == pytest.approx(0.3)
    # Les deux restent lisibles separement dans la restitution.
    assert "accord" in str(prudent) and "abstention" in str(prudent)


def test_offres_non_annotees_ignorees():
    """Sans reference, un verdict ne peut etre ni confirme ni infirme.

    Les compter comme erreurs mesurerait l'incompletude de l'annotation.
    """
    bilan = mesurer([qualif(1, Verdict.RETENUE), qualif(99, Verdict.RETENUE)], {"q": {1: True}})
    assert bilan.total == 1


def test_offre_pertinente_pour_une_seule_requete_compte_comme_convenant():
    """Le rabattement des jugements par requete vers un jugement par offre.

    Penche du cote de l'inclusion : ecarter une offre qu'une requete a retenue
    supprimerait une candidature possible, ce qui est plus couteux que de la
    laisser passer.
    """
    annotations = {"q1": {1: False}, "q2": {1: True}}
    bilan = mesurer([qualif(1, Verdict.RETENUE)], annotations)
    assert bilan.justes == 1


def test_faux_retenus_et_faux_ecartes_distingues():
    """Les deux erreurs n'ont pas le meme cout et ne doivent pas etre sommees."""
    bilan = mesurer(
        [qualif(1, Verdict.RETENUE), qualif(2, Verdict.ECARTEE)],
        {"q": {1: False, 2: True}},
    )
    assert bilan.faux_retenus == 1
    assert bilan.faux_ecartes == 1


# ── Le piège de l'abstention totale ──────────────────────────────────────────


def test_abstention_totale_donne_un_accord_nul_et_non_parfait():
    """Zero decision juste sur zero decision : 0/0 ne doit pas valoir 1.0."""
    bilan = mesurer(
        [qualif(i, Verdict.A_REVOIR) for i in (1, 2, 3)], {"q": {1: True, 2: True, 3: False}}
    )
    assert bilan.accord == 0.0
    assert bilan.abstention == 1.0
    assert bilan.couverture == 0.0


def test_avertissement_sur_abstention_totale():
    bilan = mesurer([qualif(i, Verdict.A_REVOIR) for i in (1, 2)], {"q": {1: True, 2: False}})
    messages = avertissements(bilan)
    assert any("zero decision" in m for m in messages)


def test_avertissement_si_trop_peu_de_cas_tranches():
    bilan = mesurer([qualif(1, Verdict.RETENUE)], {"q": {1: True}})
    assert any("varie enormement" in m for m in avertissements(bilan))


def test_avertissement_si_abstention_majoritaire():
    quals = [qualif(i, Verdict.A_REVOIR) for i in range(1, 30)]
    quals += [qualif(i, Verdict.RETENUE) for i in range(30, 55)]
    annotations = {"q": dict.fromkeys(range(1, 55), True)}
    assert any("renvoie donc la majorite" in m for m in avertissements(mesurer(quals, annotations)))


def test_avertissement_si_agent_trop_severe():
    """L'erreur la plus couteuse : supprimer une candidature possible."""
    quals = [qualif(i, Verdict.ECARTEE) for i in range(1, 30)]
    annotations = {"q": dict.fromkeys(range(1, 30), True)}
    assert any("trop severe" in m for m in avertissements(mesurer(quals, annotations)))


def test_avertissement_si_agent_trop_permissif():
    quals = [qualif(i, Verdict.RETENUE) for i in range(1, 30)]
    annotations = {"q": dict.fromkeys(range(1, 30), False)}
    assert any("trop permissif" in m for m in avertissements(mesurer(quals, annotations)))


def test_aucun_cas_mesurable():
    messages = avertissements(mesurer([qualif(1, Verdict.RETENUE)], {}))
    assert any("Aucun cas mesurable" in m for m in messages)


def test_bon_agent_sans_avertissement():
    quals = [qualif(i, Verdict.RETENUE) for i in range(1, 30)]
    annotations = {"q": dict.fromkeys(range(1, 30), True)}
    assert avertissements(mesurer(quals, annotations)) == []


# ── Comparaison de juges ─────────────────────────────────────────────────────


def test_le_tableau_montre_les_deux_colonnes():
    """Gagner en accord en s'abstenant davantage n'est pas un progres."""
    a = mesurer([qualif(1, Verdict.RETENUE), qualif(2, Verdict.ECARTEE)], {"q": {1: True, 2: True}})
    a.modele = "permissif"
    b = mesurer(
        [qualif(1, Verdict.RETENUE), qualif(2, Verdict.A_REVOIR)], {"q": {1: True, 2: True}}
    )
    b.modele = "prudent"

    tableau = comparer_juges([a, b])

    assert "Accord" in tableau and "Abstention" in tableau
    assert "permissif" in tableau and "prudent" in tableau


# ── Dépôt ────────────────────────────────────────────────────────────────────


class FauxCurseur:
    def __init__(self, journal, resultats):
        self.journal, self.resultats, self._dernier = journal, resultats, []

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def __iter__(self):
        return iter(self._dernier)

    def execute(self, sql, params=None):
        self.journal.append((sql, params))
        self._dernier = self.resultats.pop(0) if self.resultats else []

    def fetchall(self):
        return self._dernier


class FausseConnexion:
    def __init__(self, resultats=None):
        self.journal, self.resultats = [], list(resultats or [])

    def cursor(self):
        return FauxCurseur(self.journal, self.resultats)


def test_enregistrer_remplace_le_verdict_precedent():
    """Changer de juge invalide les verdicts anterieurs.

    Les conserver ferait cohabiter des jugements issus de criteres differents
    sans que rien ne les distingue.
    """
    connexion = FausseConnexion()
    DepotQualifications(connexion).enregistrer(qualif(1, Verdict.RETENUE))
    sql, _ = connexion.journal[0]
    assert "ON CONFLICT (offre_id) DO UPDATE" in sql


def test_repartition_expose_les_trois_issues():
    connexion = FausseConnexion(resultats=[[("retenue", 5), ("a_revoir", 2)]])
    compte = DepotQualifications(connexion).repartition()
    assert compte == {"retenue": 5, "ecartee": 0, "a_revoir": 2}


def test_offres_a_qualifier_exclut_les_deja_jugees():
    connexion = FausseConnexion(resultats=[[]])
    DepotQualifications(connexion).offres_a_qualifier()
    sql, _ = connexion.journal[0]
    assert "LEFT JOIN qualification" in sql
    assert "q.offre_id IS NULL" in sql


# ── Decouplage : critere d'acceptation 7 ─────────────────────────────────────


def test_le_chemin_de_recherche_ignore_la_qualification():
    """« Le systeme reste interrogeable lorsque l'agent est desactive. »

    Verifie sur le code plutot que sur le comportement : constater que la
    recherche fonctionne une fois, table vide, pourrait passer par chance — un
    import inutilise n'echoue pas. L'absence de mention interdit la dependance
    au lieu de constater qu'elle ne s'est pas manifestee.

    Ce test echouera le jour ou quelqu'un branchera la qualification dans le
    chemin de recherche. C'est exactement ce qu'on veut : le critere est un
    engagement, pas une observation.
    """
    racine = Path(__file__).resolve().parents[1] / "src"
    surveilles = list((racine / "recherche").rglob("*.py")) + [racine / "api" / "service.py"]

    fautifs = [
        chemin.name
        for chemin in surveilles
        if "qualification" in chemin.read_text(encoding="utf-8")
    ]
    assert fautifs == [], f"couplage introduit dans {fautifs}"


def test_la_qualification_ne_depend_pas_du_moteur():
    """Reciproquement : qualifier ne doit pas exiger un index vectoriel.

    Sans cela, il faudrait avoir indexe le corpus pour pouvoir le juger, alors
    que les deux operations sont independantes.
    """
    source = (
        Path(__file__).resolve().parents[1] / "src" / "agents" / "qualification.py"
    ).read_text(encoding="utf-8")
    assert "moteur" not in source
    assert "stockage_vectoriel" not in source
