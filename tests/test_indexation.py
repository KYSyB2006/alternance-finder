"""Tests de l'encodage et de l'indexation.

Aucun modèle n'est téléchargé : `EncodeurDeterministe` tient le rôle. Ce qui
est vérifié ici n'est pas la qualité sémantique — elle relève de l'évaluation
du jalon J13 — mais la mécanique autour : lots, reprise, cohérence des
dimensions, ordre préservé.
"""

import math
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from collecte.depot import DepotOffres  # noqa: E402
from indexation.encodeur import (  # noqa: E402
    DimensionIncoherente,
    Encodeur,
    EncodeurDeterministe,
    EncodeurTransformers,
    normaliser_vecteur,
)
from indexation.indexeur import Indexeur, est_degenere  # noqa: E402
from stockage_vectoriel import DialecteVectoriel, ModeVectoriel  # noqa: E402

# ── Normalisation de vecteurs ────────────────────────────────────────────────


def test_normaliser_donne_une_norme_unitaire():
    v = normaliser_vecteur([3.0, 4.0])
    assert math.isclose(math.sqrt(sum(x * x for x in v)), 1.0)
    assert v == pytest.approx([0.6, 0.8])


def test_normaliser_vecteur_nul_ne_produit_pas_de_nan():
    """Diviser par zéro propagerait des NaN jusque dans l'index, sans erreur."""
    v = normaliser_vecteur([0.0, 0.0, 0.0])
    assert v == [0.0, 0.0, 0.0]
    assert not any(math.isnan(x) for x in v)


def test_normaliser_preserve_la_direction():
    a = normaliser_vecteur([1.0, 2.0, 3.0])
    b = normaliser_vecteur([2.0, 4.0, 6.0])
    assert a == pytest.approx(b)


# ── Encodeur déterministe ────────────────────────────────────────────────────


def test_encodeur_respecte_le_protocole():
    assert isinstance(EncodeurDeterministe(), Encodeur)


def test_encodeur_produit_la_bonne_dimension():
    encodeur = EncodeurDeterministe(dimension=384)
    vecteurs = encodeur.encoder(["a", "b"])
    assert len(vecteurs) == 2
    assert all(len(v) == 384 for v in vecteurs)


def test_encodeur_dimension_configurable():
    assert len(EncodeurDeterministe(dimension=64).encoder(["x"])[0]) == 64


def test_encodeur_est_reproductible():
    a = EncodeurDeterministe().encoder(["Data Analyst"])[0]
    b = EncodeurDeterministe().encoder(["Data Analyst"])[0]
    assert a == b


def test_encodeur_distingue_les_textes():
    v = EncodeurDeterministe().encoder(["Data Analyst", "Boulanger"])
    assert v[0] != v[1]


def test_encodeur_vecteurs_unitaires():
    for v in EncodeurDeterministe().encoder(["a", "bb", "ccc"]):
        assert math.isclose(math.sqrt(sum(x * x for x in v)), 1.0, rel_tol=1e-9)


def test_encodeur_lot_vide():
    assert EncodeurDeterministe().encoder([]) == []


def test_encodeur_preserve_l_ordre():
    textes = [f"texte {i}" for i in range(10)]
    vecteurs = EncodeurDeterministe().encoder(textes)
    seuls = [EncodeurDeterministe().encoder([t])[0] for t in textes]
    assert vecteurs == seuls


# ── Dépôt simulé ─────────────────────────────────────────────────────────────


class DepotSimule:
    """Dépôt en mémoire, respectant le contrat utilisé par l'indexeur."""

    def __init__(self, offres):
        self.restantes = list(offres)  # [(id, texte)]
        self.vecteurs = {}
        self.appels_ecriture = 0

    def sans_vecteur(self, limite=1000):
        return self.restantes[:limite]

    def enregistrer_vecteurs(self, paires):
        self.appels_ecriture += 1
        for identifiant, vecteur in paires:
            self.vecteurs[identifiant] = vecteur
        encodes = {i for i, _ in paires}
        self.restantes = [(i, t) for i, t in self.restantes if i not in encodes]
        return len(paires)


# ── Indexeur ─────────────────────────────────────────────────────────────────


def test_indexation_complete():
    depot = DepotSimule([(i, f"offre {i}") for i in range(10)])
    bilan = Indexeur(depot, EncodeurDeterministe(), taille_lot=4).indexer()

    assert bilan.offres_encodees == 10
    assert len(depot.vecteurs) == 10
    assert depot.restantes == []


def test_indexation_par_lots():
    depot = DepotSimule([(i, f"offre {i}") for i in range(10)])
    bilan = Indexeur(depot, EncodeurDeterministe(), taille_lot=4).indexer()

    assert bilan.lots == 3  # 4 + 4 + 2
    assert depot.appels_ecriture == 3


def test_indexation_ecrit_chaque_lot_avant_le_suivant():
    """Garantit la reprise : une interruption ne perd que le lot en cours."""
    depot = DepotSimule([(i, f"offre {i}") for i in range(6)])
    indexeur = Indexeur(depot, EncodeurDeterministe(), taille_lot=2)

    indexeur.indexer(maximum=2)
    assert len(depot.vecteurs) == 2  # deja persiste
    assert len(depot.restantes) == 4

    indexeur.indexer()  # reprend ou on s'etait arrete
    assert len(depot.vecteurs) == 6


def test_indexation_respecte_le_maximum():
    depot = DepotSimule([(i, f"offre {i}") for i in range(100)])
    bilan = Indexeur(depot, EncodeurDeterministe(), taille_lot=10).indexer(maximum=25)
    assert bilan.offres_encodees == 25


def test_indexation_corpus_deja_complet():
    depot = DepotSimule([])
    bilan = Indexeur(depot, EncodeurDeterministe()).indexer()
    assert bilan.offres_encodees == 0
    assert bilan.lots == 0


def test_indexation_associe_le_bon_vecteur_au_bon_identifiant():
    depot = DepotSimule([(7, "Data Analyst"), (9, "Boulanger")])
    Indexeur(depot, EncodeurDeterministe(), taille_lot=10).indexer()

    attendu = EncodeurDeterministe().encoder(["Data Analyst", "Boulanger"])
    assert depot.vecteurs[7] == attendu[0]
    assert depot.vecteurs[9] == attendu[1]


def test_bilan_calcule_le_debit():
    depot = DepotSimule([(i, f"o{i}") for i in range(5)])
    bilan = Indexeur(depot, EncodeurDeterministe()).indexer()
    assert bilan.debit > 0
    assert bilan.modele.startswith("deterministe")


# ── Contrôles de cohérence ───────────────────────────────────────────────────


class EncodeurIncomplet(EncodeurDeterministe):
    """Renvoie moins de vecteurs que de textes : l'ordre devient indéfini."""

    def encoder(self, textes):
        return super().encoder(textes)[:-1] if textes else []


class EncodeurMauvaiseDimension(EncodeurDeterministe):
    def encoder(self, textes):
        return [[0.0] * 128 for _ in textes]


def test_erreur_si_nombre_de_vecteurs_incoherent():
    depot = DepotSimule([(i, f"o{i}") for i in range(4)])
    with pytest.raises(ValueError, match="ordre des resultats"):
        Indexeur(depot, EncodeurIncomplet(), taille_lot=4).indexer()


def test_erreur_si_dimension_incoherente():
    """Sans ce contrôle, l'erreur remonterait de PostgreSQL, bien plus loin."""
    depot = DepotSimule([(1, "o")])
    with pytest.raises(ValueError, match="dimension"):
        Indexeur(depot, EncodeurMauvaiseDimension(dimension=384)).indexer()


def test_rien_n_est_ecrit_si_le_controle_echoue():
    depot = DepotSimule([(1, "o")])
    with pytest.raises(ValueError):
        Indexeur(depot, EncodeurMauvaiseDimension(dimension=384)).indexer()
    assert depot.vecteurs == {}


# ── Écriture des vecteurs côté dépôt ─────────────────────────────────────────


class FauxCurseur:
    def __init__(self, journal):
        self.journal = journal

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def execute(self, sql, params=None):
        self.journal.append((sql, params))

    def fetchall(self):
        return []

    def fetchone(self):
        return None


class FausseConnexion:
    def __init__(self):
        self.journal = []

    def cursor(self):
        return FauxCurseur(self.journal)


PGVECTOR = DialecteVectoriel(ModeVectoriel.PGVECTOR)
TABLEAU = DialecteVectoriel(ModeVectoriel.TABLEAU)


def test_enregistrer_vecteurs_formate_pour_pgvector():
    connexion = FausseConnexion()
    DepotOffres(connexion, dialecte=PGVECTOR).enregistrer_vecteurs([(1, [0.5, -0.25, 0.125])])

    sql, params = connexion.journal[0]
    assert "UPDATE offre SET vecteur" in sql
    assert "::vector" in sql
    assert params[0] == "[0.500000,-0.250000,0.125000]"
    assert params[1] == 1


def test_enregistrer_vecteurs_formate_pour_tableau():
    """Le repli passe une liste native, pas un litteral textuel."""
    connexion = FausseConnexion()
    DepotOffres(connexion, dialecte=TABLEAU).enregistrer_vecteurs([(1, [0.5, -0.25])])

    sql, params = connexion.journal[0]
    assert "::float8[]" in sql
    assert "::vector" not in sql
    assert params[0] == [0.5, -0.25]


def test_enregistrer_vecteurs_lot_vide():
    connexion = FausseConnexion()
    assert DepotOffres(connexion, dialecte=PGVECTOR).enregistrer_vecteurs([]) == 0
    assert connexion.journal == []


def test_enregistrer_vecteurs_compte_les_lignes():
    connexion = FausseConnexion()
    n = DepotOffres(connexion, dialecte=PGVECTOR).enregistrer_vecteurs([(1, [0.1]), (2, [0.2])])
    assert n == 2


# ── Vecteurs degeneres ───────────────────────────────────────────────────────
#
# Un encodeur renvoie un vecteur nul quand le texte ne produit aucun trait
# connu. Le stocker ferait diverger les deux dialectes : pgvector renvoie NaN
# pour sa distance, le repli renvoie 1.0, et le classement differe donc selon
# le serveur. Ces tests fixent le fait qu'un tel vecteur n'est pas ecrit.


def test_est_degenere_reconnait_le_vecteur_nul():
    assert est_degenere([0.0, 0.0, 0.0]) is True
    assert est_degenere([]) is True


def test_est_degenere_accepte_toute_composante_non_nulle():
    assert est_degenere([0.0, -0.0, 1e-12]) is False
    assert est_degenere([-1.0, 0.0]) is False


class EncodeurAvecNuls(EncodeurDeterministe):
    """Renvoie un vecteur nul pour les textes listes, normal pour les autres."""

    def __init__(self, textes_nuls, dimension=8):
        super().__init__(dimension=dimension)
        self.textes_nuls = set(textes_nuls)

    def encoder(self, textes):
        normaux = super().encoder(textes)
        return [
            [0.0] * self.dimension if t in self.textes_nuls else v
            for t, v in zip(textes, normaux, strict=True)
        ]


def test_vecteur_degenere_non_ecrit():
    depot = DepotSimule([(1, "bon"), (2, "vide"), (3, "bon aussi")])
    bilan = Indexeur(depot, EncodeurAvecNuls(["vide"]), taille_lot=10).indexer()

    assert set(depot.vecteurs) == {1, 3}
    assert bilan.offres_encodees == 2
    assert bilan.degenerees == 1


def test_indexation_termine_meme_si_tout_est_degenere():
    """Sans memoire des tentatives, la boucle tournerait indefiniment.

    L'offre n'etant pas ecrite, `sans_vecteur` la renvoie au tour suivant :
    la file ne se vide jamais. Ce test echouerait par expiration du delai, pas
    par assertion — d'ou son importance.
    """
    depot = DepotSimule([(1, "vide"), (2, "vide")])
    bilan = Indexeur(depot, EncodeurAvecNuls(["vide"]), taille_lot=1).indexer()

    assert bilan.offres_encodees == 0
    assert bilan.degenerees == 2
    assert depot.vecteurs == {}


def test_degenerees_signalees_dans_le_bilan():
    depot = DepotSimule([(1, "bon"), (2, "vide")])
    bilan = Indexeur(depot, EncodeurAvecNuls(["vide"]), taille_lot=10).indexer()
    assert "sans signal" in str(bilan)


def test_bilan_sans_degenerees_reste_silencieux():
    """Ne pas encombrer la sortie normale d'une mention toujours a zero."""
    depot = DepotSimule([(1, "bon")])
    bilan = Indexeur(depot, EncodeurDeterministe(dimension=8), taille_lot=10).indexer()
    assert "sans signal" not in str(bilan)


def test_lot_mixte_ecrit_les_exploitables_et_progresse():
    """Un lot partiellement degenere ne doit ni tout perdre ni bloquer."""
    depot = DepotSimule([(1, "vide"), (2, "bon"), (3, "vide"), (4, "bon")])
    bilan = Indexeur(depot, EncodeurAvecNuls(["vide"]), taille_lot=2).indexer()

    assert set(depot.vecteurs) == {2, 4}
    assert bilan.offres_encodees == 2
    assert bilan.degenerees == 2


# ── Garde-fou de dimension de l'encodeur neuronal ────────────────────────────


class FauxModeleTransformers:
    def __init__(self, dimension):
        self._dimension = dimension

    def get_sentence_embedding_dimension(self):
        return self._dimension


def test_modele_de_mauvaise_dimension_rejete(monkeypatch):
    """Un modele de 768 dimensions dans une colonne vector(384) doit echouer tot.

    Sans ce controle, l'erreur n'apparaitrait qu'a l'insertion, sous la forme
    d'un message PostgreSQL sur le type `vector` — apres avoir encode tout le
    corpus, c'est-a-dire apres plusieurs minutes de calcul perdues.
    """
    encodeur = EncodeurTransformers(dimension_attendue=384)
    monkeypatch.setattr(encodeur, "_modele", None)
    monkeypatch.setitem(
        sys.modules,
        "sentence_transformers",
        type("M", (), {"SentenceTransformer": lambda *_: FauxModeleTransformers(768)}),
    )

    with pytest.raises(DimensionIncoherente, match="768"):
        encodeur._charger()


def test_modele_de_bonne_dimension_accepte(monkeypatch):
    encodeur = EncodeurTransformers(dimension_attendue=384)
    monkeypatch.setitem(
        sys.modules,
        "sentence_transformers",
        type("M", (), {"SentenceTransformer": lambda *_: FauxModeleTransformers(384)}),
    )
    assert encodeur.dimension == 384


def test_lot_vide_n_appelle_pas_le_modele():
    """Charger le modele prend plusieurs secondes : inutile pour une liste vide."""
    assert EncodeurTransformers().encoder([]) == []


def test_le_nom_du_modele_est_expose():
    """Consigne avec les vecteurs : deux modeles donnent des distances incomparables."""
    assert EncodeurTransformers(nom_modele="un/modele").nom == "un/modele"
