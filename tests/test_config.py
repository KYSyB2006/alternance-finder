"""Tests du chargement de configuration.

Module resté sans test jusqu'ici, alors qu'il conditionne toute connexion à la
base — un défaut ici se manifeste par un « mot de passe incorrect » qui envoie
chercher au mauvais endroit. Les cas couverts viennent de problèmes réellement
rencontrés à l'installation.
"""

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from config import charger_env, parametres_pg  # noqa: E402

CLES = (
    "PGHOST",
    "PGPORT",
    "PGDATABASE",
    "PGUSER",
    "PGPASSWORD",
    "FT_CLIENT_ID",
    "AAA",
    "ALTERNANCE_IGNORER_ENV",
)


@pytest.fixture(autouse=True)
def environnement_propre():
    """Isole chaque test : sans cela, l'ordre d'exécution changerait le résultat."""
    sauvegarde = {c: os.environ.get(c) for c in CLES}
    for c in CLES:
        os.environ.pop(c, None)
    yield
    for c, v in sauvegarde.items():
        if v is None:
            os.environ.pop(c, None)
        else:
            os.environ[c] = v


def ecrire(tmp_path, contenu):
    chemin = tmp_path / ".env"
    chemin.write_text(contenu, encoding="utf-8")
    return chemin


# ── Chargement de base ───────────────────────────────────────────────────────


def test_fichier_absent_renvoie_faux(tmp_path):
    """Permet à l'appelant de distinguer « absent » de « présent mais vide »."""
    assert charger_env(tmp_path / "inexistant.env") is False


def test_charge_les_paires_simples(tmp_path):
    charger_env(ecrire(tmp_path, "PGHOST=serveur\nPGPORT=5433\n"))
    assert os.environ["PGHOST"] == "serveur"
    assert os.environ["PGPORT"] == "5433"


def test_ignore_commentaires_et_lignes_vides(tmp_path):
    charger_env(ecrire(tmp_path, "# commentaire\n\n   \nPGHOST=x\n# autre\n"))
    assert os.environ["PGHOST"] == "x"


def test_ignore_les_lignes_sans_egal(tmp_path):
    charger_env(ecrire(tmp_path, "ligne sans egal\nPGHOST=x\n"))
    assert os.environ["PGHOST"] == "x"


def test_tolere_les_espaces_autour_du_egal(tmp_path):
    charger_env(ecrire(tmp_path, "  PGHOST  =  serveur  \n"))
    assert os.environ["PGHOST"] == "serveur"


# ── Déguillemetage — le défaut réellement rencontré ──────────────────────────


def test_retire_les_guillemets_doubles(tmp_path):
    """Cas vécu : PGPASSWORD="" transmettait deux caracteres au serveur."""
    charger_env(ecrire(tmp_path, 'PGPASSWORD="secret"\n'))
    assert os.environ["PGPASSWORD"] == "secret"


def test_retire_les_guillemets_simples(tmp_path):
    charger_env(ecrire(tmp_path, "PGPASSWORD='secret'\n"))
    assert os.environ["PGPASSWORD"] == "secret"


def test_guillemets_vides_donnent_une_chaine_vide(tmp_path):
    """Et non la chaine de deux caracteres `""`, qui serait envoyee telle quelle."""
    charger_env(ecrire(tmp_path, 'PGPASSWORD=""\n'))
    assert os.environ["PGPASSWORD"] == ""


def test_guillemets_internes_preserves(tmp_path):
    """Un mot de passe peut legitimement contenir un guillemet."""
    charger_env(ecrire(tmp_path, 'PGPASSWORD=mot"de"passe\n'))
    assert os.environ["PGPASSWORD"] == 'mot"de"passe'


def test_guillemet_unique_non_apparie_preserve(tmp_path):
    charger_env(ecrire(tmp_path, 'PGPASSWORD="incomplet\n'))
    assert os.environ["PGPASSWORD"] == '"incomplet'


def test_guillemets_de_types_differents_non_retires(tmp_path):
    charger_env(ecrire(tmp_path, "PGPASSWORD=\"melange'\n"))
    assert os.environ["PGPASSWORD"] == "\"melange'"


# ── Valeur particulières ─────────────────────────────────────────────────────


def test_valeur_contenant_un_egal(tmp_path):
    """Les mots de passe et jetons en contiennent souvent."""
    charger_env(ecrire(tmp_path, "FT_CLIENT_ID=abc=def=ghi\n"))
    assert os.environ["FT_CLIENT_ID"] == "abc=def=ghi"


def test_valeur_vide(tmp_path):
    charger_env(ecrire(tmp_path, "PGPASSWORD=\n"))
    assert os.environ["PGPASSWORD"] == ""


def test_accents_conserves(tmp_path):
    charger_env(ecrire(tmp_path, "AAA=café\n"))
    assert os.environ["AAA"] == "café"


# ── Priorité fichier / environnement ─────────────────────────────────────────


def test_le_fichier_ecrase_par_defaut(tmp_path):
    """Modifier .env puis relancer doit prendre effet.

    L'inverse laisserait une ancienne valeur de session masquer la correction,
    ce qui est particulièrement déroutant pendant une mise au point.
    """
    os.environ["PGHOST"] = "ancien"
    charger_env(ecrire(tmp_path, "PGHOST=nouveau\n"))
    assert os.environ["PGHOST"] == "nouveau"


def test_mode_sans_ecrasement(tmp_path):
    os.environ["PGHOST"] = "ancien"
    charger_env(ecrire(tmp_path, "PGHOST=nouveau\n"), ecraser=False)
    assert os.environ["PGHOST"] == "ancien"


def test_sans_ecrasement_remplit_ce_qui_manque(tmp_path):
    os.environ["PGHOST"] = "ancien"
    charger_env(ecrire(tmp_path, "PGHOST=nouveau\nPGPORT=5433\n"), ecraser=False)
    assert os.environ["PGHOST"] == "ancien"
    assert os.environ["PGPORT"] == "5433"


# ── Échappatoire pour les appelants externes ─────────────────────────────────


def test_ignorer_env_neutralise_le_chargement(tmp_path, monkeypatch):
    """Permet à un appelant de piloter la connexion sans être écrasé.

    Cas d'usage : `scripts/base_ephemere.py` pointe les scripts vers une base
    temporaire. Sans cette échappatoire, le .env de la machine reprendrait la
    main et les scripts interrogeraient la mauvaise base.
    """
    monkeypatch.setenv("ALTERNANCE_IGNORER_ENV", "1")
    os.environ["PGHOST"] = "impose"
    assert charger_env(ecrire(tmp_path, "PGHOST=du_fichier\n")) is False
    assert os.environ["PGHOST"] == "impose"


@pytest.mark.parametrize("valeur", ["", "0", "false", "False"])
def test_valeurs_neutres_laissent_le_chargement_actif(tmp_path, monkeypatch, valeur):
    """Une variable vide ou à zéro ne doit pas désactiver le chargement.

    Sans cela, exporter la variable à 0 pour « la désactiver » produirait
    l'effet inverse de celui recherché.
    """
    monkeypatch.setenv("ALTERNANCE_IGNORER_ENV", valeur)
    assert charger_env(ecrire(tmp_path, "PGHOST=du_fichier\n")) is True
    assert os.environ["PGHOST"] == "du_fichier"


def test_ignorer_env_accepte_toute_valeur_affirmative(tmp_path, monkeypatch):
    monkeypatch.setenv("ALTERNANCE_IGNORER_ENV", "oui")
    assert charger_env(ecrire(tmp_path, "PGHOST=du_fichier\n")) is False


# ── Paramètres de connexion ──────────────────────────────────────────────────


def test_parametres_par_defaut():
    p = parametres_pg()
    assert p["host"] == "localhost"
    assert p["port"] == 5432
    assert p["dbname"] == "alternance"
    assert p["user"] == "postgres"
    assert p["password"] == ""


def test_parametres_lus_depuis_l_environnement(tmp_path):
    charger_env(
        ecrire(tmp_path, "PGHOST=db\nPGPORT=5433\nPGDATABASE=test\nPGUSER=u\nPGPASSWORD=p\n")
    )
    assert parametres_pg() == {
        "host": "db",
        "port": 5433,
        "dbname": "test",
        "user": "u",
        "password": "p",
    }


def test_port_converti_en_entier(tmp_path):
    """psycopg accepte une chaine, mais un entier evite les surprises de typage."""
    charger_env(ecrire(tmp_path, "PGPORT=5433\n"))
    assert parametres_pg()["port"] == 5433
    assert isinstance(parametres_pg()["port"], int)


def test_parametres_utilisables_directement(tmp_path):
    """La forme doit correspondre a la signature de psycopg.connect."""
    charger_env(ecrire(tmp_path, "PGHOST=db\n"))
    assert set(parametres_pg()) == {"host", "port", "dbname", "user", "password"}
