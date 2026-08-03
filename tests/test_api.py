"""Tests du service HTTP.

`TestClient` exécute l'application sans lancer de serveur. Un moteur simulé
remplace le vrai : ce qui est vérifié ici est la traduction HTTP → moteur —
codes de statut, validation des paramètres, forme des réponses — et non la
qualité de la recherche, testée ailleurs.
"""

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from api import service  # noqa: E402
from recherche.moteur import Resultat  # noqa: E402


class MoteurSimule:
    def __init__(self, resultats=None, leve=None):
        self.resultats = resultats if resultats is not None else []
        self.leve = leve
        self.appels = []

    def _repondre(self, nom, requete, k, contraintes=None):
        self.appels.append({"systeme": nom, "requete": requete, "k": k, "contraintes": contraintes})
        if self.leve:
            raise self.leve
        return self.resultats[:k]

    def recherche_mots_cles(self, requete, k=10):
        return self._repondre("S0", requete, k)

    def recherche_semantique(self, requete, k=10):
        return self._repondre("S1", requete, k)

    def recherche_hybride(self, requete, contraintes, k=10):
        return self._repondre("S2", requete, k, contraintes)

    def comparer(self, requete, contraintes=None, k=10):
        return {
            "S0": self.recherche_mots_cles(requete, k),
            "S1": self.recherche_semantique(requete, k),
        }


def resultats(n=3):
    return [
        Resultat(
            offre_id=i,
            intitule=f"Offre {i}",
            entreprise="Acme",
            commune="90 - BELFORT",
            score=1.0 - i * 0.1,
            rang=i,
        )
        for i in range(1, n + 1)
    ]


@pytest.fixture
def client():
    service._etat["moteur"] = None
    return TestClient(service.app)


@pytest.fixture
def client_configure():
    moteur = MoteurSimule(resultats(3))
    service.configurer(moteur)
    client = TestClient(service.app)
    yield client, moteur
    service._etat["moteur"] = None


# ── Santé ────────────────────────────────────────────────────────────────────


def test_sante_sans_moteur(client):
    reponse = client.get("/sante")
    assert reponse.status_code == 200
    assert reponse.json() == {"statut": "ok", "moteur_configure": False}


def test_sante_avec_moteur(client_configure):
    client, _ = client_configure
    assert client.get("/sante").json()["moteur_configure"] is True


def test_recherche_sans_moteur_renvoie_503(client):
    """Le service répond mais n'est pas utilisable : 503, pas 500."""
    reponse = client.get("/recherche", params={"q": "data"})
    assert reponse.status_code == 503
    assert "moteur non configure" in reponse.json()["detail"]


# ── Recherche ────────────────────────────────────────────────────────────────


def test_recherche_reponse_bien_formee(client_configure):
    client, _ = client_configure
    corps = client.get("/recherche", params={"q": "data analyst"}).json()

    assert corps["requete"] == "data analyst"
    assert corps["systeme"] == "S1"
    assert corps["nombre"] == 3
    assert corps["resultats"][0]["intitule"] == "Offre 1"
    assert set(corps["resultats"][0]) == {
        "offre_id",
        "intitule",
        "entreprise",
        "commune",
        "score",
        "rang",
        "url",
    }


def test_systeme_par_defaut_est_s1(client_configure):
    client, moteur = client_configure
    client.get("/recherche", params={"q": "x"})
    assert moteur.appels[0]["systeme"] == "S1"


@pytest.mark.parametrize("systeme", ["S0", "S1", "S2"])
def test_chaque_systeme_est_exposé(client_configure, systeme):
    client, moteur = client_configure
    reponse = client.get("/recherche", params={"q": "x", "systeme": systeme})
    assert reponse.status_code == 200
    assert moteur.appels[-1]["systeme"] == systeme


def test_systeme_inconnu_rejete(client_configure):
    client, _ = client_configure
    assert client.get("/recherche", params={"q": "x", "systeme": "S9"}).status_code == 422


def test_requete_vide_rejetee(client_configure):
    client, _ = client_configure
    assert client.get("/recherche", params={"q": ""}).status_code == 422


def test_requete_absente_rejetee(client_configure):
    client, _ = client_configure
    assert client.get("/recherche").status_code == 422


@pytest.mark.parametrize("k,attendu", [(1, 200), (100, 200), (0, 422), (101, 422)])
def test_bornes_de_k(client_configure, k, attendu):
    client, _ = client_configure
    assert client.get("/recherche", params={"q": "x", "k": k}).status_code == attendu


def test_k_transmis_au_moteur(client_configure):
    client, moteur = client_configure
    client.get("/recherche", params={"q": "x", "k": 7})
    assert moteur.appels[0]["k"] == 7


# ── Contraintes ──────────────────────────────────────────────────────────────


def test_contraintes_transmises_a_s2(client_configure):
    client, moteur = client_configure
    client.get(
        "/recherche",
        params={
            "q": "x",
            "systeme": "S2",
            "alternance_uniquement": True,
            "niveau_maximum": 3,
            "departements": "90,25",
        },
    )

    contraintes = moteur.appels[0]["contraintes"]
    assert contraintes.alternance_uniquement is True
    assert contraintes.niveau_maximum == 3
    assert contraintes.departements == frozenset({"90", "25"})


def test_departements_tolere_les_espaces(client_configure):
    client, moteur = client_configure
    client.get("/recherche", params={"q": "x", "systeme": "S2", "departements": " 90 , 25 ,"})
    assert moteur.appels[0]["contraintes"].departements == frozenset({"90", "25"})


def test_rythme_invalide_rejete(client_configure):
    client, _ = client_configure
    assert client.get("/recherche", params={"q": "x", "rythme": "stage"}).status_code == 422


def test_niveau_hors_bornes_rejete(client_configure):
    client, _ = client_configure
    assert client.get("/recherche", params={"q": "x", "niveau_maximum": 0}).status_code == 422
    assert client.get("/recherche", params={"q": "x", "niveau_maximum": 9}).status_code == 422


# ── Erreurs du moteur ────────────────────────────────────────────────────────


def test_encodeur_absent_donne_503():
    """Une indisponibilité de composant n'est pas une erreur du client."""
    service.configurer(MoteurSimule(leve=ValueError("aucun encodeur fourni")))
    client = TestClient(service.app)
    reponse = client.get("/recherche", params={"q": "x"})
    assert reponse.status_code == 503
    assert "aucun encodeur" in reponse.json()["detail"]
    service._etat["moteur"] = None


# ── Comparaison ──────────────────────────────────────────────────────────────


def test_comparer_renvoie_tous_les_systemes(client_configure):
    client, _ = client_configure
    corps = client.get("/comparer", params={"q": "data"}).json()
    assert set(corps["systemes"]) == {"S0", "S1"}
    assert corps["requete"] == "data"


def test_comparer_resultats_serialises(client_configure):
    client, _ = client_configure
    corps = client.get("/comparer", params={"q": "data"}).json()
    premier = corps["systemes"]["S0"][0]
    assert premier["intitule"] == "Offre 1"
    assert "score" in premier and "rang" in premier


# ── Documentation ────────────────────────────────────────────────────────────


def test_openapi_expose_les_routes(client_configure):
    client, _ = client_configure
    chemins = client.get("/openapi.json").json()["paths"]
    assert {"/sante", "/recherche", "/comparer"} <= set(chemins)


# ── Page d'accueil ───────────────────────────────────────────────────────────


def test_page_accueil_servie(client_configure):
    """Le fichier statique doit exister la ou le service le cherche.

    Un deplacement ou un renommage ne se verrait qu'a l'ouverture du
    navigateur, sur une erreur 500 sans rapport apparent avec la recherche.
    """
    client, _ = client_configure
    reponse = client.get("/")
    assert reponse.status_code == 200
    assert "text/html" in reponse.headers["content-type"]


def test_page_accueil_contient_l_interface(client_configure):
    client, _ = client_configure
    corps = client.get("/").text
    assert "<html" in corps.lower()
    # L'interface appelle l'API : sans cet appel, la page est une coquille.
    assert "/recherche" in corps


def test_page_accueil_hors_du_schema_openapi(client_configure):
    """La page n'est pas une ressource d'API : elle encombrerait la doc."""
    client, _ = client_configure
    assert "/" not in client.get("/openapi.json").json()["paths"]


# ── Annotation ───────────────────────────────────────────────────────────────


class DepotAnnotationsSimule:
    def __init__(self, jugements=None):
        self.enregistres = []
        self.supprimes = []
        self._jugements = dict(jugements or {})

    def jugements(self, requete):
        return dict(self._jugements)

    def enregistrer(self, requete, offre_id, pertinent):
        self.enregistres.append((requete, offre_id, pertinent))
        self._jugements[offre_id] = pertinent

    def supprimer(self, requete, offre_id):
        self.supprimes.append((requete, offre_id))
        self._jugements.pop(offre_id, None)

    def requetes_annotees(self):
        return [{"requete": "data", "jugees": 3, "pertinentes": 2, "derniere": None}]

    def total(self):
        return len(self._jugements)


@pytest.fixture
def client_annotation():
    moteur = MoteurSimule(resultats(3))
    depot = DepotAnnotationsSimule()
    service.configurer(moteur, connexion=object())
    service.app.dependency_overrides[service.obtenir_depot_annotations] = lambda: depot
    yield TestClient(service.app), depot
    service.app.dependency_overrides.clear()
    service._etat["moteur"] = None
    service._etat["connexion"] = None


def test_annotation_sans_connexion_renvoie_503():
    """Le service reste utilisable en lecture seule ; l'annotation, non.

    Moteur configure mais connexion absente : c'est la configuration reelle
    d'un service demarre sans droit d'ecriture. Repondre 503 vaut mieux
    qu'echouer au milieu d'un enregistrement.
    """
    service.configurer(MoteurSimule(resultats(2)))  # sans connexion
    client = TestClient(service.app)

    reponse = client.get("/annotation/lot", params={"q": "data"})
    assert reponse.status_code == 503
    assert "annotation indisponible" in reponse.json()["detail"]

    # L'ecriture aussi, sinon le refus ne servirait a rien.
    ecriture = client.post("/annotation", json={"requete": "d", "offre_id": 1, "pertinent": True})
    assert ecriture.status_code == 503

    service._etat["moteur"] = None
    service._etat["connexion"] = None


def test_recherche_reste_disponible_sans_connexion():
    """La lecture ne doit pas etre penalisee par l'absence d'ecriture."""
    service.configurer(MoteurSimule(resultats(2)))
    client = TestClient(service.app)
    assert client.get("/recherche", params={"q": "data"}).status_code == 200
    service._etat["moteur"] = None


def test_lot_ne_contient_aucune_provenance(client_annotation):
    """La propriete centrale, verifiee sur la charge utile reellement envoyee."""
    client, _ = client_annotation
    corps = client.get("/annotation/lot", params={"q": "data"}).json()

    assert corps["total"] == 3
    for offre in corps["offres"]:
        assert set(offre) == {"offre_id", "intitule", "entreprise", "commune", "deja_juge"}

    texte = client.get("/annotation/lot", params={"q": "data"}).text.lower()
    for marqueur in ('"s0"', '"s1"', '"s2"', "systeme", "score", '"rang"'):
        assert marqueur not in texte


def test_lot_requete_vide_rejetee(client_annotation):
    client, _ = client_annotation
    assert client.get("/annotation/lot", params={"q": ""}).status_code == 422


def test_profondeur_bornee(client_annotation):
    client, _ = client_annotation
    assert client.get("/annotation/lot", params={"q": "x", "profondeur": 0}).status_code == 422
    assert client.get("/annotation/lot", params={"q": "x", "profondeur": 31}).status_code == 422
    assert client.get("/annotation/lot", params={"q": "x", "profondeur": 30}).status_code == 200


def test_jugement_enregistre(client_annotation):
    client, depot = client_annotation
    reponse = client.post("/annotation", json={"requete": "data", "offre_id": 2, "pertinent": True})
    assert reponse.status_code == 204
    assert depot.enregistres == [("data", 2, True)]


def test_jugement_negatif_enregistre(client_annotation):
    client, depot = client_annotation
    client.post("/annotation", json={"requete": "data", "offre_id": 2, "pertinent": False})
    assert depot.enregistres[0][2] is False


def test_jugement_incomplet_rejete(client_annotation):
    client, _ = client_annotation
    assert client.post("/annotation", json={"requete": "data"}).status_code == 422
    assert client.post("/annotation", json={"offre_id": 1, "pertinent": True}).status_code == 422


def test_retrait_remet_l_offre_en_attente(client_annotation):
    """Distinct de « non pertinent » : l'abstention n'est pas un verdict."""
    client, depot = client_annotation
    reponse = client.delete("/annotation", params={"requete": "data", "offre_id": 2})
    assert reponse.status_code == 204
    assert depot.supprimes == [("data", 2)]


def test_jugements_reportes_dans_le_lot(client_annotation):
    """Permet de reprendre une session la ou elle s'etait arretee."""
    client, depot = client_annotation
    client.post("/annotation", json={"requete": "data", "offre_id": 2, "pertinent": True})

    corps = client.get("/annotation/lot", params={"q": "data"}).json()
    par_id = {o["offre_id"]: o["deja_juge"] for o in corps["offres"]}
    assert par_id[2] is True
    assert par_id[1] is None
    assert corps["jugees"] == 1


def test_avancement(client_annotation):
    client, _ = client_annotation
    corps = client.get("/annotation/avancement").json()
    assert corps["requetes"][0]["requete"] == "data"


def test_page_annotation_servie(client_annotation):
    client, _ = client_annotation
    reponse = client.get("/annotation")
    assert reponse.status_code == 200
    assert "text/html" in reponse.headers["content-type"]


def test_page_annotation_ne_divulgue_aucun_systeme():
    """Le HTML lui-meme ne doit rien apprendre : ni libelle, ni logique de tri."""
    page = (Path(service.__file__).parent / "statique" / "annotation.html").read_text(
        encoding="utf-8"
    )
    for marqueur in ("S0", "S1", "S2"):
        assert marqueur not in page


def test_page_annotation_affiche_la_progression_vers_200():
    """Compteur alimente par /annotation/avancement (corps.total), pas une valeur figee."""
    page = (Path(service.__file__).parent / "statique" / "annotation.html").read_text(
        encoding="utf-8"
    )
    assert "progression-globale" in page
    assert "200 couples annot" in page
    assert "corps.total" in page
