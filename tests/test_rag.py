"""Tests du RAG, sans base ni modèle : les deux sont simulés."""

import sys
from pathlib import Path

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from generation.llm import ClientOllama, ModeleIndisponible
from generation.rag import (
    LONGUEUR_DESCRIPTION,
    MAX_OFFRES_FILTREES,
    SANS_REPONSE,
    AssistantRAG,
    Source,
    construire_messages,
    verifier_citations,
)
from recherche.moteur import Resultat


class FauxMoteur:
    """Moteur et connexion à la fois : le RAG n'utilise que ces méthodes."""

    def __init__(self, resultats, descriptions):
        self.resultats, self.descriptions = resultats, descriptions
        self.connexion = self

    def recherche_hybride(self, requete, contraintes, k):
        return self.resultats[:k]

    def recherche_mots_cles(self, requete, k):
        return self.resultats[:k]

    def cursor(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def execute(self, sql, parametres):
        self.ids = parametres[0]

    def fetchall(self):
        # Ordre inversé : SQL ne garantit pas celui de la recherche.
        return [(i, self.descriptions[i]) for i in reversed(self.ids)]


class FauxModele:
    def __init__(self, texte):
        self.texte, self.appels = texte, []

    def generer(self, messages):
        self.appels.append(messages)
        return self.texte


def assistant(texte, vide=False):
    resultats = [
        Resultat(42, "Data analyst", "Kappa", "Paris", 0.9, 1),
        Resultat(7, "Développeur", None, None, 0.5, 2),
    ]
    descriptions = {42: "<p>Maîtrise de SQL</p>" + "x" * 3000, 7: None}
    return AssistantRAG(FauxMoteur([] if vide else resultats, descriptions), FauxModele(texte))


def test_chaque_offre_garde_sa_description():
    sources = assistant("").recuperer("SQL ?")
    assert [(s.numero, s.offre_id) for s in sources] == [(1, 42), (2, 7)]
    assert sources[0].description.startswith("Maîtrise de SQL")
    assert len(sources[0].description) == LONGUEUR_DESCRIPTION
    assert sources[1].description == ""


def test_le_prompt_contient_les_offres_et_la_question():
    systeme, utilisateur = construire_messages("SQL ?", assistant("").recuperer("SQL ?"))
    assert SANS_REPONSE in systeme["content"]
    assert "[1] Data analyst" in utilisateur["content"]
    assert "Description : non fournie" in utilisateur["content"]
    assert utilisateur["content"].endswith("Question : SQL ?")


@pytest.mark.parametrize(
    ("texte", "attendu"),
    [
        ("Kappa [1].", ((1,), ())),
        ("Les deux [1, 2].", ((1, 2), ())),
        ("Kappa [1] et Omega [9].", ((1,), (9,))),
        ("Aucune source.", ((), ())),
    ],
)
def test_verifier_citations(texte, attendu):
    sources = [Source(n, n, "x", None, None, "") for n in (1, 2)]
    assert verifier_citations(texte, sources) == attendu


@pytest.mark.parametrize(
    ("texte", "fiable"),
    [
        ("Kappa demande SQL [1].", True),
        ("Omega demande SQL [9].", False),
        ("Kappa demande SQL.", False),
        (SANS_REPONSE, True),
        (f"[1] {SANS_REPONSE}", False),
    ],
)
def test_fiabilite(texte, fiable):
    assert assistant(texte).repondre("SQL ?").fiable is fiable


def test_sans_offre_le_modele_n_est_pas_appele():
    a = assistant("inventé", vide=True)
    assert a.repondre("SQL ?").texte == SANS_REPONSE
    assert a.modele.appels == []


def test_filtre_sur_un_mot_garde_toutes_les_offres():
    total = MAX_OFFRES_FILTREES + 3
    resultats = [Resultat(i, f"Offre {i}", None, None, 1.0, i) for i in range(1, total + 1)]
    moteur = FauxMoteur(resultats, {i: "SQL" for i in range(1, total + 1)})
    reponse = AssistantRAG(moteur, FauxModele("Oui [1].")).repondre_contenant("Résume", "SQL")
    assert len(reponse.trouvees) == total
    assert len(reponse.sources) == MAX_OFFRES_FILTREES


def test_filtre_sans_resultat_n_appelle_pas_le_modele():
    a = assistant("inventé", vide=True)
    reponse = a.repondre_contenant("Résume", "COBOL")
    assert reponse.abstention and reponse.trouvees == ()
    assert a.modele.appels == []


class FausseSession:
    def __init__(self, statut=200, corps=None, erreur=None):
        self.status_code, self.corps, self.erreur = statut, corps, erreur

    def post(self, url, json, timeout):
        self.envoi = (url, json)
        if self.erreur:
            raise self.erreur
        return self

    def json(self):
        return self.corps


def test_ollama_renvoie_le_texte():
    session = FausseSession(corps={"message": {"content": " Bonjour "}})
    messages = [{"role": "user", "content": "x"}]
    assert ClientOllama("m", "http://h/", session=session).generer(messages) == "Bonjour"
    url, corps = session.envoi
    assert url == "http://h/api/chat"
    assert corps["messages"] == messages and corps["stream"] is False


@pytest.mark.parametrize(
    ("session", "message"),
    [
        (FausseSession(erreur=requests.ConnectionError()), "lancer"),
        (FausseSession(erreur=requests.Timeout()), "plus petit"),
        (FausseSession(statut=404), "ollama pull"),
        (FausseSession(statut=500), "500"),
        (FausseSession(corps={}), "illisible"),
    ],
)
def test_ollama_explique_ses_pannes(session, message):
    with pytest.raises(ModeleIndisponible, match=message):
        ClientOllama(session=session).generer([])
