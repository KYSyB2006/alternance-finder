"""Adaptateur Adzuna — agrégateur généraliste, palier gratuit ~1000 appels/mois.

Documentation utilisée (récupérée le 31 juillet 2026) :
`https://developer.adzuna.com/overview` et `https://developer.adzuna.com/docs/search`.

Racine de l'API : `https://api.adzuna.com/v1/api`
Route : `/jobs/{pays}/search/{page}` — `pays="fr"` pour la France, confirmée
disponible dans la liste des pays couverts par Adzuna.
Authentification : `app_id` et `app_key` en paramètres de requête (pas
d'en-tête, contrairement aux deux autres sources).
Format : `content-type=application/json` force une réponse JSON plutôt que le
HTML ou JSONP renvoyés par défaut à un client sans en-tête `Accept` explicite.

`results_per_page` : 50 au maximum, valeur documentée par des intégrations
tierces plutôt que par la page officielle (qui ne la précise pas) — retenue
ici par prudence, à revoir si l'API renvoie moins que demandé sans erreur.

Ce que l'API ne fait pas
────────────────────────
Pas de recherche par code ROME : Adzuna est un agrégateur généraliste, sans
référentiel de métiers français. Le paramètre `code_rome` du protocole
`Source` est donc ignoré ici.

Le paramètre `where` d'Adzuna attend un nom de lieu ou un code postal, pas un
numéro de département (« 90 », « 25 »...). Passer directement le
`departement` de nos requêtes produirait un filtre géographique silencieusement
faux plutôt qu'une erreur explicite.

Révision : la table de correspondance vérifiée qui manquait ci-dessus existe
maintenant (`collecte.departements`, sourcée du Code officiel géographique de
l'INSEE — voir son en-tête pour la provenance exacte). `departement` est donc
converti en son chef-lieu avant d'être passé à `where`, sauf si l'appelant
fournit déjà un `where` explicite, qui prime. Un code de département inconnu
ne fait pas échouer la collecte : `collecte.departements.chef_lieu` renvoie
`None`, la recherche reste alors sans filtre géographique plutôt que d'utiliser
une valeur fausse — un avertissement est journalisé pour que ça reste visible.
"""

from __future__ import annotations

import logging
import time
from typing import Any

import requests

from collecte.departements import chef_lieu
from collecte.normalisation import Offre, _date_iso, _texte

logger = logging.getLogger(__name__)

URL_BASE = "https://api.adzuna.com/v1/api"
TAILLE_PAGE_MAX = 50


class SourceAdzuna:
    """Implémente le protocole `collecte.sources.Source`."""

    nom = "adzuna"

    def __init__(
        self,
        app_id: str | None,
        app_key: str | None,
        pays: str = "fr",
        session: requests.Session | None = None,
        pause_max: float = 60.0,
    ) -> None:
        self._app_id = app_id
        self._app_key = app_key
        self._pays = pays
        self._session = session or requests.Session()
        self._pause_max = pause_max
        self.appels_consommes = 0

    @property
    def disponible(self) -> bool:
        return bool(self._app_id and self._app_key)

    def collecter(self, mots_cles: str, maximum: int = 100, **options: Any) -> list[Offre]:
        """Interroge `/jobs/{pays}/search/{page}`, avec pagination par page.

        `**options` accepte `where` (nom de lieu Adzuna) si l'appelant en
        fournit un explicitement, et `departement` sinon — converti en
        chef-lieu via `collecte.departements.chef_lieu`, voir la note de
        module.
        """
        if not self.disponible:
            raise RuntimeError("SourceAdzuna indisponible : ADZUNA_APP_ID/ADZUNA_APP_KEY absents")

        recoltees: list[dict[str, Any]] = []
        page = 1

        ou = options.get("where")
        if not ou and options.get("departement"):
            ou = chef_lieu(options["departement"])
            if ou is None:
                logger.warning(
                    "Adzuna : departement %r inconnu, recherche sans filtre geographique",
                    options["departement"],
                )

        while len(recoltees) < maximum:
            taille = min(TAILLE_PAGE_MAX, maximum - len(recoltees))
            params: dict[str, Any] = {
                "app_id": self._app_id,
                "app_key": self._app_key,
                "results_per_page": taille,
                "content-type": "application/json",
            }
            if mots_cles:
                params["what"] = mots_cles
            if ou:
                params["where"] = ou

            charge = self._appeler(page, params)
            if charge is None:
                break

            resultats = charge.get("results") or []
            if not resultats:
                break

            recoltees.extend(resultats)
            if len(resultats) < taille:
                break  # derniere page

            page += 1

        return [depuis_reponse_adzuna(o) for o in recoltees[:maximum]]

    def _appeler(
        self, page: int, params: dict[str, Any], tentatives: int = 4
    ) -> dict[str, Any] | None:
        url = f"{URL_BASE}/jobs/{self._pays}/search/{page}"
        attente = 2.0
        for tentative in range(1, tentatives + 1):
            reponse = self._session.get(url, params=params, timeout=30)
            self.appels_consommes += 1

            if reponse.status_code == 200:
                return reponse.json()

            if reponse.status_code == 429:
                indique = reponse.headers.get("Retry-After")
                pause = float(indique) if indique and indique.isdigit() else attente
                pause = min(pause, self._pause_max)
                logger.warning(
                    "Adzuna : quota atteint, pause de %.0f s (tentative %d)", pause, tentative
                )
                time.sleep(pause)
                attente *= 2
                continue

            if 500 <= reponse.status_code < 600:
                logger.warning(
                    "Adzuna : erreur serveur %d, nouvelle tentative", reponse.status_code
                )
                time.sleep(attente)
                attente *= 2
                continue

            reponse.raise_for_status()

        logger.error("Adzuna : echec apres %d tentatives sur %s", tentatives, params)
        return None


def depuis_reponse_adzuna(brut: dict[str, Any]) -> Offre:
    """Convertit une offre du format Adzuna vers notre modèle.

    Correspondance directe avec l'exemple de réponse documenté sur
    `developer.adzuna.com/docs/search` : `id`, `title`, `description`,
    `company.display_name`, `location.display_name`, `contract_type` (ou
    `contract_time` selon l'offre), `latitude`/`longitude`, `created`,
    `redirect_url` — présent sur les deux exemples de la page officielle,
    donc traité comme systématique plutôt qu'optionnel.
    """
    lieu = brut.get("location") or {}
    entreprise = brut.get("company") or {}
    contrat = brut.get("contract_type") or brut.get("contract_time")

    latitude = brut.get("latitude")
    longitude = brut.get("longitude")

    return Offre(
        source="adzuna",
        source_id=str(brut.get("id", "")),
        intitule=_texte(brut.get("title")) or "sans intitule",
        description=_texte(brut.get("description")),
        entreprise=_texte(entreprise.get("display_name")),
        code_rome=None,  # non fourni par Adzuna, voir la note de module
        type_contrat=_texte(contrat),
        commune=_texte(lieu.get("display_name")),
        code_postal=None,  # non fourni par Adzuna
        latitude=float(latitude) if latitude is not None else None,
        longitude=float(longitude) if longitude is not None else None,
        date_publication=_date_iso(brut.get("created")),
        url=_texte(brut.get("redirect_url")),
    )
