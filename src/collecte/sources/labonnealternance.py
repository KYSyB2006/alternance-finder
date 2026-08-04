"""Adaptateur La Bonne Alternance — API de l'État, gratuite, dédiée à l'alternance.

Documentation utilisée pour écrire ce module
─────────────────────────────────────────────
La page publique (« Recherche d'opportunités d'emploi en alternance » sur
`api.apprentissage.beta.gouv.fr/fr/explorer/recherche-offre`) est une
application React qui ne livre pas les paramètres bruts au chargement. Ceux-ci
viennent du dépôt source du SDK officiel `mission-apprentissage/api-apprentissage`
(révision `6b2d5a3`, licence MIT), récupéré le 31 juillet 2026 :

- route, paramètres de requête et authentification :
  `sdk/src/routes/jobs/job.routes.openapi.ts` (opération `jobSearch`) et
  `sdk/src/client/client.ts`
- description des champs de réponse (`identifier`, `workplace`, `offer`,
  `contract`, `publication`, `apply`) : section « Détail des données » de la
  page publique ci-dessus.

Révision, premier appel réel effectué (`scripts/verifier_lba.py`, jeton
`LBA_API_KEY` d'un compte réel) : les deux hypothèses ci-dessus sont
tranchées. `workplace.location.geopoint` est bien du GeoJSON `{type,
coordinates: [longitude, latitude]}`, confirmé tel quel. En revanche
`workplace.location.address` est **l'adresse postale complète**
(« RUE DU CAPITAINE GEORGES 20130 CARGESE »), pas la seule commune —
et la stocker telle quelle dans `Offre.commune` aurait cassé la
déduplication multi-plateformes : l'empreinte se calcule sur
(intitulé, entreprise, **commune**), donc une même offre vue aussi sur
France Travail (`commune="Cargèse"`) n'aurait jamais été reconnue comme
identique. `depuis_reponse_lba` extrait donc la ville et le code postal
de la fin de l'adresse plutôt que de tout faire porter par `commune`.

Ce que l'API ne fait pas
────────────────────────
Pas de recherche par mots-clés libres : les critères disponibles sont codes
ROME, RNCP, géolocalisation, niveau de diplôme cible et département. Le
paramètre `mots_cles` du protocole `Source` est donc **ignoré** ici — il ne
s'applique qu'à France Travail. Un appel sans `code_rome` ni `departement`
n'est pas rejeté par l'API (tous les paramètres sont optionnels) mais revient
à demander l'intégralité du corpus national, ce qui n'est pas l'usage prévu
dans ce projet.

Authentification par jeton statique (en-tête `Authorization: Bearer <jeton>`),
sans renouvellement OAuth2 contrairement à France Travail — le jeton est
délivré une fois depuis l'espace développeur.

Limite de débit annoncée par la documentation : 60 appels par minute et par
consommateur.
"""

from __future__ import annotations

import logging
import re
import time
from typing import Any

import requests

from collecte.normalisation import Offre, _date_iso, _texte

logger = logging.getLogger(__name__)

URL_BASE = "https://api.apprentissage.beta.gouv.fr/api"
URL_RECHERCHE = f"{URL_BASE}/job/v1/search"

# `workplace.location.address` est l'adresse postale complete (voir l'en-tete
# du module) : "<voie...> <code postal> <ville>". Le code postal, cinq
# chiffres, sert d'ancre pour separer la ville du reste — meilleur effort, une
# adresse contenant un second nombre a cinq chiffres avant le code postal
# tromperait l'extraction. `_code_postal_plausible` reduit ce risque en
# rejetant les captures hors de la plage reelle des codes postaux francais,
# mais ne l'elimine pas : un numero de batiment ou de commande qui tombe
# lui-meme dans la plage plausible (par ex. 12345) reste indetectable, faute
# d'un autre repere dans un champ texte libre non structure.
_CP_ET_VILLE = re.compile(r"(\d{5})[,\s]+(.+)$")

# Plage plausible des codes postaux francais : metropole 01000-95999,
# Monaco 98000, DOM 971xx-976xx et Nouvelle-Caledonie/TOM jusqu'a 98890.
# Une borne large plutot qu'une liste exhaustive de departements valides —
# le but est d'ecarter les valeurs manifestement impossibles (00000, 99999),
# pas de valider un departement precis.
_CODE_POSTAL_MIN = 1_000
_CODE_POSTAL_MAX = 98_890


def _code_postal_plausible(code: str) -> bool:
    return _CODE_POSTAL_MIN <= int(code) <= _CODE_POSTAL_MAX


# Cf. sdk/src/routes/jobs/job.routes.openapi.ts : enum du parametre
# target_diploma_level. 3=CAP/BEP, 4=Bac, 5=Bac+2, 6=Bac+3/4, 7=Bac+5.
NIVEAUX_DIPLOME_VALIDES = frozenset({"3", "4", "5", "6", "7"})


class SourceLaBonneAlternance:
    """Implémente le protocole `collecte.sources.Source`."""

    nom = "labonnealternance"

    def __init__(
        self,
        jeton: str | None,
        session: requests.Session | None = None,
        pause_max: float = 60.0,
    ) -> None:
        self._jeton = jeton
        self._session = session or requests.Session()
        self._pause_max = pause_max
        self.appels_consommes = 0

    @property
    def disponible(self) -> bool:
        return bool(self._jeton)

    def collecter(self, mots_cles: str, maximum: int = 100, **options: Any) -> list[Offre]:
        """Interroge `/job/v1/search`.

        `mots_cles` est ignoré (voir la note de module) : le filtrage passe
        par `code_rome` et `departement`, lus dans `options` pour rester
        compatible avec les requêtes produites par l'agent de veille — voir
        `agents.veille.grille_candidates`.

        L'API ne documente pas de pagination sur cette route : elle renvoie
        en une fois toutes les offres correspondant aux critères. `maximum`
        borne donc seulement ce qui est conservé côté client, pas ce qui est
        demandé côté serveur.
        """
        if not self.disponible:
            raise RuntimeError("SourceLaBonneAlternance indisponible : LBA_API_KEY absent")

        params = self._parametres(options)
        charge = self._appeler(params)
        if charge is None:
            return []

        for avertissement in charge.get("warnings") or []:
            logger.warning(
                "La Bonne Alternance : %s (%s)",
                avertissement.get("message"),
                avertissement.get("code"),
            )

        offres_brutes = charge.get("jobs") or []
        return [depuis_reponse_lba(o) for o in offres_brutes[:maximum]]

    def _parametres(self, options: dict[str, Any]) -> dict[str, Any]:
        params: dict[str, Any] = {}

        code_rome = options.get("code_rome")
        if code_rome:
            params["romes"] = code_rome

        departement = options.get("departement")
        if departement:
            params["departements"] = departement

        rncp = options.get("rncp")
        if rncp:
            params["rncp"] = rncp

        niveau = options.get("target_diploma_level")
        if niveau is not None:
            if niveau not in NIVEAUX_DIPLOME_VALIDES:
                raise ValueError(f"target_diploma_level invalide : {niveau!r} (attendu 3 a 7)")
            params["target_diploma_level"] = niveau

        for cle in ("longitude", "latitude", "radius", "opco"):
            if options.get(cle) is not None:
                params[cle] = options[cle]

        return params

    def _appeler(self, params: dict[str, Any], tentatives: int = 4) -> dict[str, Any] | None:
        """Un appel HTTP, avec réessai sur 429 et sur les erreurs serveur.

        Même politique de réessai que `collecte.client.ClientFranceTravail`,
        volontairement dupliquée plutôt que factorisée : les deux API ont des
        conventions d'erreur proches mais non garanties identiques, et un
        partage prématuré coûterait plus cher à défaire qu'à écrire deux fois.
        """
        attente = 2.0
        for tentative in range(1, tentatives + 1):
            reponse = self._session.get(
                URL_RECHERCHE,
                params=params,
                headers={"Authorization": f"Bearer {self._jeton}"},
                timeout=30,
            )
            self.appels_consommes += 1

            if reponse.status_code == 200:
                return reponse.json()

            if reponse.status_code == 429:
                indique = reponse.headers.get("Retry-After")
                pause = float(indique) if indique and indique.isdigit() else attente
                pause = min(pause, self._pause_max)
                logger.warning(
                    "La Bonne Alternance : quota atteint, pause de %.0f s (tentative %d)",
                    pause,
                    tentative,
                )
                time.sleep(pause)
                attente *= 2
                continue

            if 500 <= reponse.status_code < 600:
                logger.warning(
                    "La Bonne Alternance : erreur serveur %d, nouvelle tentative",
                    reponse.status_code,
                )
                time.sleep(attente)
                attente *= 2
                continue

            reponse.raise_for_status()

        logger.error("La Bonne Alternance : echec apres %d tentatives sur %s", tentatives, params)
        return None


def _commune_et_code_postal(adresse: str | None) -> tuple[str | None, str | None]:
    """Sépare ville et code postal de l'adresse postale complète renvoyée par
    l'API — voir `_CP_ET_VILLE` et la note de module."""
    if not adresse:
        return None, None

    correspondance = _CP_ET_VILLE.search(adresse.strip())
    if not correspondance or not _code_postal_plausible(correspondance.group(1)):
        # Pas de code postal detectable, ou nombre capture hors de la plage
        # plausible (un numero precedant le vrai code postal, par exemple) :
        # on garde l'adresse entiere plutot que d'accepter une valeur
        # fausse, au prix d'une empreinte moins fiable pour cette offre
        # precise.
        return _texte(adresse), None

    return _texte(correspondance.group(2)), correspondance.group(1)


def depuis_reponse_lba(brut: dict[str, Any]) -> Offre:
    """Convertit une offre du format La Bonne Alternance vers notre modèle.

    Voir l'en-tête du module pour la provenance de cette correspondance de
    champs, confirmée par un appel réel.
    """
    identifiant = brut.get("identifier") or {}
    offre = brut.get("offer") or {}
    contrat = brut.get("contract") or {}
    lieu_travail = brut.get("workplace") or {}
    localisation = lieu_travail.get("location") or {}
    publication = brut.get("publication") or {}

    geopoint = localisation.get("geopoint") or {}
    coordonnees = geopoint.get("coordinates") or []
    longitude = coordonnees[0] if len(coordonnees) > 0 else None
    latitude = coordonnees[1] if len(coordonnees) > 1 else None

    codes_rome = [c for c in (offre.get("rome_codes") or []) if c]
    types_contrat = [t for t in (contrat.get("type") or []) if t]
    postuler = brut.get("apply") or {}
    commune, code_postal = _commune_et_code_postal(localisation.get("address"))

    return Offre(
        source="labonnealternance",
        source_id=str(identifiant.get("id", "")),
        intitule=_texte(offre.get("title")) or "sans intitule",
        description=_texte(offre.get("description")),
        entreprise=_texte(lieu_travail.get("name")) or _texte(lieu_travail.get("legal_name")),
        code_rome=",".join(codes_rome) if codes_rome else None,
        type_contrat=", ".join(types_contrat) if types_contrat else None,
        commune=commune,
        code_postal=code_postal,
        latitude=float(latitude) if latitude is not None else None,
        longitude=float(longitude) if longitude is not None else None,
        date_publication=_date_iso(publication.get("creation")),
        url=_texte(postuler.get("url")),
    )
