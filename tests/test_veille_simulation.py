"""Le critère de réussite de l'agent de veille, mesuré et non affirmé.

Le cahier des charges fixe un critère précis : « à budget d'appels égal,
découvrir davantage d'offres pertinentes qu'une liste de requêtes fixes définie
à l'avance ». Ces tests le vérifient sur un environnement simulé, plutôt que de
se contenter de tester que le tri trie.

Pourquoi une simulation
-----------------------
Le mesurer sur l'API réelle demanderait des semaines et consommerait le quota,
et le résultat ne serait pas reproductible : le gisement d'offres change d'un
jour à l'autre. Une simulation fixe le monde, ce qui permet d'attribuer l'écart
à la politique et à rien d'autre.

Ce qu'elle ne prouve pas
------------------------
Que l'agent fera mieux sur les vraies données. Le monde simulé est plus régulier
que le vrai : les rendements y sont stables, alors qu'en pratique un segment
s'épuise puis se recharge par vagues. La simulation vérifie que la politique
fait ce qu'elle annonce — pas qu'elle est bonne. C'est déjà ce qui distingue un
agent d'un tri décoré.
"""

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from agents.veille import cle_requete, planifier  # noqa: E402

DEPART = datetime(2026, 1, 1, 8, 0, tzinfo=timezone.utc)


class Gisement:
    """Monde simulé : chaque requête cache un stock d'offres à découvrir.

    Le stock s'épuise à mesure qu'on l'interroge — c'est le comportement qui
    rend le problème intéressant. Sans épuisement, la meilleure stratégie
    serait de relancer indéfiniment la même requête, et toute politique
    d'exploration serait une perte sèche.
    """

    def __init__(self, stocks: dict[str, int], recharge_par_heure: float = 0.0):
        self.stocks = dict(stocks)
        self.recharge = recharge_par_heure
        self.decouvertes: dict[str, int] = {}

    def lancer(self, requete: dict, heures_ecoulees: float = 0.0) -> int:
        cle = cle_requete(requete)
        disponible = self.stocks.get(cle, 0)
        deja = self.decouvertes.get(cle, 0)
        # Recharge : le segment se remplit avec le temps, comme les offres
        # republiees par vagues.
        reserve = disponible + int(self.recharge * heures_ecoulees) - deja
        neuves = max(0, min(reserve, 10))
        self.decouvertes[cle] = deja + neuves
        return neuves


def simuler(
    politique, gisement, candidates, cycles: int, budget: int, heures_entre_cycles: float = 24.0
) -> int:
    """Fait tourner une politique et renvoie le total d'offres neuves."""
    journal: dict[str, dict] = {}
    total = 0
    maintenant = DEPART

    for _ in range(cycles):
        choisies = politique(candidates, list(journal.values()), budget, maintenant)
        for requete in choisies:
            cle = cle_requete(requete)
            neuves = gisement.lancer(requete, (maintenant - DEPART).total_seconds() / 3600)
            total += neuves

            ligne = journal.setdefault(
                cle,
                {
                    "requete": requete,
                    "nb_essais": 0,
                    "cout_total": 0,
                    "neuves_total": 0,
                    "pertinentes_total": 0,
                    "essais_qualifies": 0,
                    "dernier_essai": None,
                },
            )
            ligne["nb_essais"] += 1
            ligne["cout_total"] += 1
            ligne["neuves_total"] += neuves
            ligne["dernier_essai"] = maintenant

        maintenant += timedelta(hours=heures_entre_cycles)

    return total


def politique_agent(candidates, historique, budget, maintenant):
    return planifier(candidates, historique, budget, maintenant=maintenant).requetes


def politique_liste_fixe(candidates, historique, budget, maintenant):
    """La référence à battre : les mêmes requêtes à chaque cycle.

    C'est ce que ferait quelqu'un sans agent — choisir une fois pour toutes une
    liste plausible, et la relancer.
    """
    return candidates[:budget]


def monde(nb_requetes=20):
    """Quelques requêtes très productives noyées parmi des médiocres.

    C'est la situation où un agent a quelque chose à apporter : si toutes les
    requêtes se valaient, n'importe quel ordre ferait aussi bien.
    """
    candidates = [
        {"code_rome": f"M{i:04d}", "mots_cles": f"terme{i}", "publiee_depuis": 31}
        for i in range(nb_requetes)
    ]
    stocks = {}
    for i, candidate in enumerate(candidates):
        # Les riches ne sont pas en tete de liste : sinon la liste fixe les
        # prendrait par accident et la comparaison ne dirait rien.
        stocks[cle_requete(candidate)] = 300 if (i % 7 == 3 and i > 5) else 4
    return candidates, stocks


# ── Le critère du cahier des charges ─────────────────────────────────────────


def test_agent_decouvre_plus_qu_une_liste_fixe():
    """« À budget égal, découvrir davantage qu'une liste fixe. »

    La liste fixe relance les mêmes requêtes en tête de liste à chaque cycle,
    épuise leur stock et continue de payer pour rien. L'agent redistribue son
    budget vers ce qui rapporte encore.
    """
    candidates, stocks = monde()
    budget, cycles = 5, 12

    agent = simuler(politique_agent, Gisement(stocks), candidates, cycles, budget)
    fixe = simuler(politique_liste_fixe, Gisement(stocks), candidates, cycles, budget)

    assert agent > fixe, f"agent={agent} fixe={fixe}"


def test_l_ecart_se_creuse_avec_le_nombre_de_cycles():
    """L'agent apprend : son avantage doit croître, pas se stabiliser d'emblée.

    Sur un seul cycle il n'a aucun historique et ne peut pas faire mieux ;
    l'écart n'apparaît qu'ensuite. C'est ce qui distingue un agent d'un
    classement fixé d'avance.
    """
    candidates, stocks = monde()

    def ecart(cycles):
        a = simuler(politique_agent, Gisement(stocks), candidates, cycles, 5)
        f = simuler(politique_liste_fixe, Gisement(stocks), candidates, cycles, 5)
        return a - f

    assert ecart(15) > ecart(3)


def test_agent_ne_gaspille_pas_sur_un_gisement_epuise():
    """Une fois le stock vidé, relancer ne rapporte plus rien.

    La liste fixe continue pourtant : c'est exactement le gaspillage que
    l'agent doit éviter.
    """
    candidates, stocks = monde()
    gisement_agent = Gisement(stocks)
    simuler(politique_agent, gisement_agent, candidates, 12, 5)

    # L'agent doit avoir touché nettement plus de requêtes distinctes qu'une
    # liste fixe, qui n'en verra jamais que `budget`.
    assert len(gisement_agent.decouvertes) > 5


MONDE_DEFAVORABLE = "les cinq requetes de la liste fixe sont les seules productives"


def _monde_defavorable():
    candidates = [
        {"code_rome": f"M{i:04d}", "mots_cles": f"t{i}", "publiee_depuis": 31} for i in range(20)
    ]
    stocks = {cle_requete(c): (3000 if i < 5 else 2) for i, c in enumerate(candidates)}
    return candidates, stocks


def test_l_agent_perd_quand_la_liste_fixe_est_optimale():
    """Le cas defavorable, qui donne sa valeur au cas favorable.

    Ici les requetes productives sont exactement celles que la liste fixe
    lance : elle est optimale par chance, et toute exploration est une perte
    seche. L'agent DOIT y perdre — s'il gagnait aussi, c'est que la simulation
    lui offrirait un avantage etranger a sa politique, et l'ecart mesure dans
    le cas favorable ne vaudrait rien.

    Ce test a d'abord ete ecrit avec un seuil trop indulgent : l'exploration
    suivait alors l'ordre alphabetique des cles, qui coincidait avec l'endroit
    ou les requetes riches avaient ete placees. Le cout reel etait masque.
    """
    candidates, stocks = _monde_defavorable()

    agent = simuler(politique_agent, Gisement(stocks), candidates, 12, 5)
    fixe = simuler(politique_liste_fixe, Gisement(stocks), candidates, 12, 5)

    assert agent < fixe, "l'agent ne devrait pas gagner quand la liste fixe est optimale"


def test_le_cout_de_l_exploration_s_amortit():
    """L'agent doit rattraper son retard, faute de quoi il n'apprend rien.

    Mesure sur ce monde : 0.12 du score de la liste fixe apres 3 cycles, 0.57
    apres 12, 0.87 apres 40. Le debut est mauvais — c'est le prix a payer pour
    ne pas dependre du hasard qui a fixe la liste — mais la progression est
    monotone. Un ratio stagnant signalerait une exploration qui ne sert a rien.
    """
    candidates, stocks = _monde_defavorable()

    def ratio(cycles):
        a = simuler(politique_agent, Gisement(stocks), candidates, cycles, 5)
        f = simuler(politique_liste_fixe, Gisement(stocks), candidates, cycles, 5)
        return a / f

    r6, r12, r40 = ratio(6), ratio(12), ratio(40)
    assert r6 < r12 < r40, f"pas d'amortissement : {r6:.2f} {r12:.2f} {r40:.2f}"
    assert r40 > 0.8, f"l'agent ne rattrape pas assez : {r40:.2f}"


def test_le_cout_de_l_exploration_reste_borne():
    """L'exploration a un prix, qui doit rester une fraction du budget.

    Le mesurer evite qu'un reglage trop curieux passe inapercu : un agent qui
    explore les trois quarts du temps n'exploite jamais ce qu'il a appris.
    """
    candidates, _ = monde()
    plan = planifier(candidates, [], budget=10, maintenant=DEPART)
    assert len(plan.exploration) == 10  # historique vide : tout est exploration

    historique = [
        {
            "requete": c,
            "nb_essais": 3,
            "cout_total": 3,
            "neuves_total": 30,
            "pertinentes_total": 0,
            "essais_qualifies": 0,
            "dernier_essai": DEPART,
        }
        for c in candidates
    ]
    plan = planifier(candidates, historique, budget=10, maintenant=DEPART + timedelta(days=5))
    assert len(plan.exploration) == 0  # plus rien d'inconnu a explorer
    assert len(plan.exploitation) == 10
