"""Plateformes d'offres interrogées par la collecte.

Le cahier des charges limitait la v1 à une seule source, en invoquant les
conditions d'utilisation. La restriction reste justifiée — mais elle ne
s'applique pas à toutes les plateformes, et distinguer les cas vaut mieux que
de renoncer à toutes.

Ce qui est possible, et ce qui ne l'est pas
──────────────────────────────────────────
**France Travail** — API publique, inscription libre sur francetravail.io.
**La Bonne Alternance** — API de l'État, gratuite, dédiée à l'alternance.
Usage non lucratif uniquement, ce qui correspond exactement à ce projet.
**Adzuna** — agrégateur, palier gratuit d'environ mille appels par mois.

**Indeed** est hors d'atteinte : l'API Publisher a fermé aux nouveaux comptes
en 2022 et a été retirée en 2024, les API survivantes sont réservées aux
partenaires, et les conditions d'utilisation interdisent l'accès automatisé.
**LinkedIn** réserve son API à ses partenaires.

Les récupérer demanderait de contourner un `robots.txt` et des conditions
explicites. Sur un dépôt public montré à des recruteurs, du code de
contournement est un passif, pas une démonstration de compétence — et la
première personne à le remarquer sera un recruteur technique.

Ce que l'ajout de sources change, et ce qu'il ne change pas
──────────────────────────────────────────────────────────
La déduplication fonctionne déjà entre plateformes sans rien y ajouter :
l'empreinte porte sur (intitulé, entreprise, commune), donc une même offre
diffusée sur trois sites n'entre qu'une fois. C'est la propriété qui rend
l'agrégation utile plutôt que bruyante, et elle était acquise avant.

En revanche la colonne `source` enregistre où l'offre a été vue **en premier**,
pas toutes ses diffusions. Voir `db/migrations/004_source_multiple.sql`.
"""

from __future__ import annotations

import os
from typing import Any, Protocol

from collecte.normalisation import Offre


class Source(Protocol):
    """Contrat commun à toutes les plateformes.

    Volontairement minimal. Chaque API a ses paramètres, sa pagination, ses
    quotas et son format ; tout cela reste enfermé dans l'adaptateur. Ce qui en
    sort est une liste d'`Offre` déjà normalisées — sinon la différence entre
    plateformes remonterait dans le reste de la chaîne, et chaque ajout de
    source obligerait à toucher le dépôt, l'indexation et la recherche.
    """

    @property
    def nom(self) -> str:
        """Identifiant court, consigné dans la colonne `source`."""

    @property
    def disponible(self) -> bool:
        """Vrai si les identifiants nécessaires sont présents.

        Permet de sauter une plateforme non configurée sans faire échouer la
        collecte entière : n'avoir de clé que pour une source sur trois doit
        rester utilisable.
        """

    def collecter(self, mots_cles: str, maximum: int = 100, **options: Any) -> list[Offre]:
        """Interroge la plateforme et renvoie des offres normalisées."""

    @property
    def appels_consommes(self) -> int:
        """Compteur cumulé, pour mesurer le coût réel d'une requête."""


def sources_disponibles(toutes: list[Source]) -> list[Source]:
    """Ne garde que les plateformes réellement configurées."""
    return [s for s in toutes if s.disponible]


def depuis_environnement() -> list[Source]:
    """Construit les trois sources depuis les variables d'environnement.

    Centralise la lecture des identifiants pour que `scripts/collecter.py` et
    `scripts/veiller.py` ne dupliquent pas ce contrat — la même leçon que
    `config.charger_env` tire déjà pour la connexion PostgreSQL. Ne renvoie
    que les sources réellement configurées : n'avoir de clé que pour une
    plateforme sur trois doit rester utilisable, voir `sources_disponibles`.
    """
    from collecte.sources.adzuna import SourceAdzuna
    from collecte.sources.france_travail import SourceFranceTravail
    from collecte.sources.labonnealternance import SourceLaBonneAlternance

    toutes: list[Source] = [
        SourceFranceTravail(
            os.environ.get("FT_CLIENT_ID"),
            os.environ.get("FT_CLIENT_SECRET"),
            scope=os.environ.get("FT_SCOPE", "api_offresdemploiv2 o2dsoffre"),
        ),
        SourceLaBonneAlternance(os.environ.get("LBA_API_KEY")),
        SourceAdzuna(
            os.environ.get("ADZUNA_APP_ID"),
            os.environ.get("ADZUNA_APP_KEY"),
        ),
    ]
    return sources_disponibles(toutes)
