"""Tests de l'abstraction du stockage vectoriel.

Ce module n'avait aucun test propre, alors que c'est sa défaillance qui avait
livré un chemin de repli inutilisable : les requêtes codaient `::vector` et
`<=>` en dur, et l'installation sans pgvector échouait sur `type "vector" does
not exist` — invisible tant que le développement se faisait avec l'extension.

Les tests d'intégration couvrent désormais les deux dialectes sur une vraie
base, mais ils exigent PostgreSQL. Ceux-ci vérifient les décisions prises avant
toute connexion — quel SQL est produit, quelle conversion est appliquée — et
tournent en quelques millisecondes.

Deux propriétés méritent l'attention particulière qu'on leur porte ici :

- le **transtypage** doit correspondre au mode, sans quoi PostgreSQL rejette la
  requête ou, pire, l'accepte en convertissant silencieusement ;
- la **détection** doit lire le catalogue système plutôt qu'un réglage, parce
  qu'un réglage peut mentir sur l'état réel du schéma.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from stockage_vectoriel import (  # noqa: E402
    DialecteVectoriel,
    ModeVectoriel,
    detecter,
    dialecte_pour,
    pgvector_utilisable,
)

PGVECTOR = DialecteVectoriel(ModeVectoriel.PGVECTOR)
TABLEAU = DialecteVectoriel(ModeVectoriel.TABLEAU)


# ── Doublures ────────────────────────────────────────────────────────────────


class FauxCurseur:
    def __init__(self, resultat):
        self.resultat = resultat

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def execute(self, sql, params=None):
        self.sql = sql

    def fetchone(self):
        return self.resultat


class FausseConnexion:
    """Connexion minimale : renvoie un type de colonne programmé."""

    def __init__(self, type_colonne=None):
        self.type_colonne = type_colonne

    def cursor(self):
        return FauxCurseur((self.type_colonne,) if self.type_colonne else None)


class TransactionSimulee:
    def __init__(self, echoue):
        self.echoue = echoue

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


class ConnexionExtension:
    """Simule une base où `CREATE EXTENSION` réussit ou est refusé."""

    def __init__(self, autorise):
        self.autorise = autorise
        self.tentatives = 0

    def transaction(self):
        return TransactionSimulee(not self.autorise)

    def execute(self, sql, params=None):
        self.tentatives += 1
        if not self.autorise:
            raise RuntimeError('permission denied to create extension "vector"')


# ── Détection de l'installabilité ────────────────────────────────────────────


def test_pgvector_utilisable_quand_la_creation_aboutit():
    assert pgvector_utilisable(ConnexionExtension(autorise=True)) is True


def test_pgvector_inutilisable_quand_la_creation_est_refusee():
    """Le cas réel : extension présente sur le serveur, droit absent.

    Interroger `pg_available_extensions` aurait répondu « disponible » et fait
    choisir la migration pgvector, qui échoue ensuite sur un refus de droits —
    après avoir écarté le repli qui, lui, aurait fonctionné.
    """
    assert pgvector_utilisable(ConnexionExtension(autorise=False)) is False


def test_detection_tente_reellement_la_creation():
    """Le seul critère fiable est l'essai : rien d'autre ne distingue les cas."""
    connexion = ConnexionExtension(autorise=True)
    pgvector_utilisable(connexion)
    assert connexion.tentatives == 1


# ── Détection du mode depuis le schéma ───────────────────────────────────────


def test_detecte_pgvector_depuis_le_type_de_colonne():
    assert detecter(FausseConnexion("vector")) is ModeVectoriel.PGVECTOR


def test_detecte_le_repli_depuis_le_type_de_colonne():
    """psycopg nomme `_float8` un tableau de double précision."""
    assert detecter(FausseConnexion("_float8")) is ModeVectoriel.TABLEAU


def test_colonne_absente_donne_un_message_actionnable():
    """Sans migration appliquée, l'erreur doit dire quoi faire."""
    with pytest.raises(RuntimeError, match="initialiser.py"):
        detecter(FausseConnexion(None))


def test_dialecte_pour_construit_depuis_la_connexion():
    assert dialecte_pour(FausseConnexion("vector")).natif is True
    assert dialecte_pour(FausseConnexion("_float8")).natif is False


# ── Conversion des vecteurs ──────────────────────────────────────────────────


def test_pgvector_attend_un_litteral_textuel():
    assert PGVECTOR.parametre([0.5, -0.25]) == "[0.5,-0.25]"


def test_pgvector_ne_perd_pas_de_precision():
    """Le littéral doit se relire à l'identique.

    L'ancienne écriture arrondissait chaque composante à 10⁻⁶, ce qui faisait
    diverger les scores des deux dialectes assez pour permuter deux offres
    quasi ex æquo. Une valeur à quinze décimales le montre.
    """
    valeur = 0.123456789012345
    assert float(PGVECTOR.parametre([valeur]).strip("[]")) == valeur


def test_repli_attend_une_liste_native():
    assert TABLEAU.parametre([0.5, -0.25]) == [0.5, -0.25]


def test_conversion_force_le_type_flottant():
    """Un entier passerait sans erreur mais changerait le type SQL déduit."""
    assert TABLEAU.parametre([1, 0]) == [1.0, 0.0]
    assert all(isinstance(x, float) for x in TABLEAU.parametre([1, 0]))


def test_litteral_sans_espace():
    """pgvector refuse les espaces dans le littéral de vecteur."""
    assert " " not in PGVECTOR.parametre([0.1, 0.2, 0.3])


def test_vecteur_vide_reste_convertible():
    assert PGVECTOR.parametre([]) == "[]"
    assert TABLEAU.parametre([]) == []


# ── SQL produit ──────────────────────────────────────────────────────────────


def test_transtypages_distincts():
    assert PGVECTOR.transtypage == "::vector"
    assert TABLEAU.transtypage == "::float8[]"


def test_mise_a_jour_utilise_le_bon_transtypage():
    assert "::vector" in PGVECTOR.sql_maj_vecteur()
    assert "::float8[]" in TABLEAU.sql_maj_vecteur()
    assert "::vector" not in TABLEAU.sql_maj_vecteur()


def test_distance_native_utilise_l_operateur_pgvector():
    assert "<=>" in PGVECTOR.expression_distance()


def test_distance_de_repli_n_utilise_aucune_syntaxe_pgvector():
    """Le défaut d'origine : du SQL pgvector émis vers une base qui l'ignore."""
    expression = TABLEAU.expression_distance()
    assert "<=>" not in expression
    assert "::vector" not in expression
    assert "unnest" in expression


def test_recherche_repete_l_expression_pour_l_index():
    """PostgreSQL n'utilise l'index que si l'expression est répétée dans ORDER BY.

    Réutiliser l'alias du SELECT compilerait, mais l'index serait ignoré et la
    recherche redeviendrait exhaustive sans que rien ne le signale.
    """
    sql = PGVECTOR.sql_recherche("id, intitule")
    assert sql.count("<=>") == 2
    assert "ORDER BY" in sql


def test_recherche_exclut_les_offres_non_indexees():
    """Une offre sans vecteur ne doit pas être classée."""
    for dialecte in (PGVECTOR, TABLEAU):
        assert "vecteur IS NOT NULL" in dialecte.sql_recherche("id")


def test_parametres_alignes_sur_les_marqueurs():
    """Un décalage ici produit une erreur SQL obscure à l'exécution."""
    for dialecte in (PGVECTOR, TABLEAU):
        sql = dialecte.sql_recherche("id, intitule")
        parametres = dialecte.parametres_recherche([0.1, 0.2], 10)
        assert sql.count("%s") == len(parametres)


def test_limite_transmise_en_dernier():
    assert PGVECTOR.parametres_recherche([0.1], 25)[-1] == 25


# ── Index ────────────────────────────────────────────────────────────────────


def test_index_hnsw_propose_en_natif():
    sql = PGVECTOR.sql_index()
    assert sql is not None
    assert "hnsw" in sql and "vector_cosine_ops" in sql


def test_aucun_index_en_repli():
    """Limite assumée du repli : la comparaison y reste exhaustive.

    Renvoyer None plutôt qu'un SQL inopérant force l'appelant à traiter le cas,
    au lieu d'exécuter une instruction qui échouerait.
    """
    assert TABLEAU.sql_index() is None


# ── Équivalence des deux dialectes ───────────────────────────────────────────


def test_les_deux_dialectes_exposent_la_meme_interface():
    """Le reste du code doit pouvoir les employer sans distinction.

    Une méthode présente d'un seul côté réintroduirait le `if mode ==` que
    cette abstraction existe pour supprimer.
    """
    for nom in (
        "parametre",
        "transtypage",
        "sql_maj_vecteur",
        "expression_distance",
        "sql_recherche",
        "parametres_recherche",
        "sql_index",
    ):
        assert hasattr(PGVECTOR, nom) and hasattr(TABLEAU, nom)


def test_marqueur_personnalisable_dans_l_expression():
    """Le moteur hybride insère l'expression dans une requête plus large."""
    for dialecte in (PGVECTOR, TABLEAU):
        assert "%(vec)s" in dialecte.expression_distance("%(vec)s")
