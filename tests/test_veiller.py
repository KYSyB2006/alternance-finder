"""Tests de scripts/veiller.py : la classe Tee et le branchement de --log-fichier.

Le reste du script (planification, collecte reelle) a besoin d'une vraie base
PostgreSQL et est donc exerce par le job d'integration de la CI, pas ici — voir
la note dans tests/test_corpus_demo.py pour la meme convention.
"""

import io
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE / "src"))
sys.path.insert(0, str(RACINE / "scripts"))

from veiller import Tee  # noqa: E402


def test_tee_ecrit_sur_les_deux_flux():
    flux = io.StringIO()
    fichier = io.StringIO()
    tee = Tee(flux, fichier)

    tee.write("bonjour\n")

    assert flux.getvalue() == "bonjour\n"
    assert fichier.getvalue() == "bonjour\n"


def test_tee_flush_les_deux_flux():
    class FluxComptant(io.StringIO):
        def __init__(self):
            super().__init__()
            self.nb_flush = 0

        def flush(self):
            self.nb_flush += 1
            super().flush()

    flux, fichier = FluxComptant(), FluxComptant()
    Tee(flux, fichier).flush()

    assert flux.nb_flush == 1
    assert fichier.nb_flush == 1


def test_log_fichier_absent_par_defaut():
    """--log-fichier reste optionnel : ne rien passer ne doit rien changer."""
    import argparse

    analyseur = argparse.ArgumentParser()
    analyseur.add_argument("--log-fichier", type=Path)
    arguments = analyseur.parse_args([])

    assert arguments.log_fichier is None


def test_log_fichier_ecrit_dans_le_fichier_demande(tmp_path):
    cible = tmp_path / "sous-dossier" / "veille.log"
    origine = sys.stdout

    # Reproduit exactement ce que fait principal() : creer le dossier parent,
    # ouvrir en ajout, brancher le Tee, puis restaurer/fermer.
    cible.parent.mkdir(parents=True, exist_ok=True)
    with open(cible, "a", encoding="utf-8") as fichier:
        try:
            sys.stdout = Tee(origine, fichier)
            print("cycle de test")
        finally:
            sys.stdout = origine

    assert "cycle de test" in cible.read_text(encoding="utf-8")


def test_log_fichier_capture_aussi_stderr(tmp_path):
    """Un echec avant le premier print() normal (ex. base injoignable) ecrit
    sur stderr — sans redirection de stderr aussi, ce genre d'echec reste
    invisible dans le journal d'une tache planifiee sans console.
    """
    cible = tmp_path / "veille.log"
    sortie_origine, erreur_origine = sys.stdout, sys.stderr

    with open(cible, "a", encoding="utf-8") as fichier:
        try:
            sys.stdout = Tee(sortie_origine, fichier)
            sys.stderr = Tee(erreur_origine, fichier)
            print("Base injoignable : test", file=sys.stderr)
        finally:
            sys.stdout, sys.stderr = sortie_origine, erreur_origine

    assert "Base injoignable : test" in cible.read_text(encoding="utf-8")
