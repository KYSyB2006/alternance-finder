"""Client de l'API France Travail « Offres d'emploi v2 ».

Deux responsabilités, et deux seulement : obtenir un jeton valide, et rapporter
des offres. Toute la logique de décision (quelles requêtes lancer) appartient à
l'agent de veille, pas ici.

Le cache disque est la décision structurante de ce module. Chaque réponse brute
est écrite sur disque avant tout traitement, ce qui permet de rejouer la chaîne
complète — normalisation, encodage, évaluation — sans reconsommer de quota.
Sans lui, chaque itération sur les métriques coûterait des appels, et le quota
deviendrait le facteur limitant du projet.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests

logger = logging.getLogger(__name__)

URL_JETON = "https://entreprise.francetravail.fr/connexion/oauth2/access_token"
URL_OFFRES = "https://api.francetravail.io/partenaire/offresdemploi/v2/offres/search"

# L'API plafonne la pagination : au-delà, elle renvoie une erreur.
TAILLE_PAGE_MAX = 150
# Marge de sécurité avant expiration du jeton, pour éviter la course.
MARGE_JETON = timedelta(seconds=60)


@dataclass(frozen=True)
class Requete:
    """Une requête de collecte : c'est aussi un « bras » pour l'agent de veille.

    Volontairement immuable et sérialisable, pour servir de clé stable dans le
    journal des essais comme dans le cache.
    """

    mots_cles: str | None = None
    code_rome: str | None = None
    departement: str | None = None
    type_contrat: str | None = None
    publiee_depuis: int | None = None  # en jours

    def parametres(self) -> dict[str, Any]:
        params: dict[str, Any] = {}
        if self.mots_cles:
            params["motsCles"] = self.mots_cles
        if self.code_rome:
            params["codeROME"] = self.code_rome
        if self.departement:
            params["departement"] = self.departement
        if self.type_contrat:
            params["typeContrat"] = self.type_contrat
        if self.publiee_depuis:
            params["publieeDepuis"] = self.publiee_depuis
        return params

    def cle(self) -> str:
        """Empreinte courte et stable, utilisée pour nommer les fichiers de cache."""
        brut = json.dumps(asdict(self), sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(brut.encode("utf-8")).hexdigest()[:16]


class QuotaDepasse(RuntimeError):
    """Levée quand l'API refuse durablement de répondre (429 répétés)."""


class EchecAuthentification(RuntimeError):
    """Levée quand l'obtention du jeton échoue.

    `reponse.raise_for_status()` seul ne donne que « 400 Client Error : Bad
    Request » — sans le corps, qui est justement ce qui distingue un
    identifiant erroné (`invalid_client`) d'un scope non souscrit sur le
    portail (`invalid_scope`), deux causes qui produisent le même code HTTP.
    """


class CacheReponses:
    """Écrit et relit les réponses brutes de l'API.

    Un fichier par appel, nommé `<cle-requete>_<horodatage>.json`. Conserver
    tous les appels plutôt que le dernier permet d'observer l'évolution du
    corpus dans le temps — utile pour régler la fréquence de collecte.
    """

    def __init__(self, racine: Path | str = "data/cache") -> None:
        self.racine = Path(racine)
        self.racine.mkdir(parents=True, exist_ok=True)

    def ecrire(self, requete: Requete, page: int, charge: dict[str, Any]) -> Path:
        horodatage = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
        chemin = self.racine / f"{requete.cle()}_p{page}_{horodatage}.json"
        enveloppe = {
            "requete": asdict(requete),
            "page": page,
            "collecte_le": datetime.now(timezone.utc).isoformat(),
            "charge": charge,
        }
        chemin.write_text(json.dumps(enveloppe, ensure_ascii=False), encoding="utf-8")
        return chemin

    def rejouer(self) -> Iterator[dict[str, Any]]:
        """Relit toutes les offres du cache, dédupliquées par identifiant source.

        C'est ce qui rend l'évaluation reproductible et gratuite : on rejoue le
        corpus déjà collecté au lieu de réinterroger l'API.
        """
        vus: set[str] = set()
        for chemin in sorted(self.racine.glob("*.json")):
            try:
                enveloppe = json.loads(chemin.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                logger.warning("cache illisible, ignore : %s", chemin.name)
                continue
            for offre in (enveloppe.get("charge") or {}).get("resultats", []):
                identifiant = str(offre.get("id", ""))
                if identifiant and identifiant in vus:
                    continue
                vus.add(identifiant)
                yield offre


class ClientFranceTravail:
    """Accès authentifié à l'API, avec renouvellement de jeton et respect des quotas."""

    def __init__(
        self,
        client_id: str,
        client_secret: str,
        scope: str = "api_offresdemploiv2 o2dsoffre",
        cache: CacheReponses | None = None,
        session: requests.Session | None = None,
        pause_max: float = 60.0,
    ) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._scope = scope
        self._cache = cache if cache is not None else CacheReponses()
        self._session = session or requests.Session()
        self._pause_max = pause_max
        self._jeton: str | None = None
        self._expire_le: datetime = datetime.min.replace(tzinfo=timezone.utc)
        self.appels_consommes = 0

    # ── Authentification ─────────────────────────────────────────────────────

    def _jeton_valide(self) -> str:
        """Renvoie un jeton, en le renouvelant s'il approche de l'expiration.

        On renouvelle avec une minute d'avance plutôt qu'à l'expiration exacte :
        un jeton qui expire pendant le vol d'une requête produit un 401 difficile
        à distinguer d'une erreur d'identifiants.
        """
        maintenant = datetime.now(timezone.utc)
        if self._jeton and maintenant < self._expire_le - MARGE_JETON:
            return self._jeton

        reponse = self._session.post(
            URL_JETON,
            params={"realm": "/partenaire"},
            data={
                "grant_type": "client_credentials",
                "client_id": self._client_id,
                "client_secret": self._client_secret,
                "scope": self._scope,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=30,
        )
        if reponse.status_code >= 400:
            corps = getattr(reponse, "text", "") or ""
            raise EchecAuthentification(
                f"echec authentification aupres de France Travail "
                f"(HTTP {reponse.status_code}) : {corps[:500]}"
            )
        charge = reponse.json()
        self._jeton = charge["access_token"]
        self._expire_le = maintenant + timedelta(seconds=int(charge.get("expires_in", 1500)))
        logger.info("jeton renouvele, valide jusqu'a %s", self._expire_le.isoformat())
        return self._jeton

    # ── Collecte ─────────────────────────────────────────────────────────────

    def _appeler(self, params: dict[str, Any], tentatives: int = 4) -> dict[str, Any] | None:
        """Un appel HTTP, avec réessai sur 429 et sur les erreurs serveur.

        Renvoie None sur 204 (aucun résultat), ce que l'API utilise au lieu
        d'un tableau vide.
        """
        attente = 2.0
        for tentative in range(1, tentatives + 1):
            reponse = self._session.get(
                URL_OFFRES,
                params=params,
                headers={"Authorization": f"Bearer {self._jeton_valide()}"},
                timeout=30,
            )
            self.appels_consommes += 1

            if reponse.status_code == 204:
                return None
            if reponse.status_code == 200:
                return reponse.json()

            if reponse.status_code == 429:
                # L'API indique parfois le delai a respecter ; sinon on double.
                indique = reponse.headers.get("Retry-After")
                pause = float(indique) if indique and indique.isdigit() else attente
                pause = min(pause, self._pause_max)
                logger.warning("quota atteint, pause de %.0f s (tentative %d)", pause, tentative)
                time.sleep(pause)
                attente *= 2
                continue

            if 500 <= reponse.status_code < 600:
                logger.warning("erreur serveur %d, nouvelle tentative", reponse.status_code)
                time.sleep(attente)
                attente *= 2
                continue

            reponse.raise_for_status()

        raise QuotaDepasse(f"echec apres {tentatives} tentatives sur {params}")

    def collecter(self, requete: Requete, maximum: int = 150) -> list[dict[str, Any]]:
        """Récupère les offres correspondant à une requête, avec pagination.

        Chaque page est écrite au cache avant d'être renvoyée : si le traitement
        aval échoue, les données restent acquises.
        """
        recoltees: list[dict[str, Any]] = []
        debut = 0
        page = 0

        while len(recoltees) < maximum:
            fin = min(debut + TAILLE_PAGE_MAX, maximum) - 1
            params = {**requete.parametres(), "range": f"{debut}-{fin}"}

            charge = self._appeler(params)
            if charge is None:
                break

            self._cache.ecrire(requete, page, charge)
            resultats = charge.get("resultats") or []
            if not resultats:
                break

            recoltees.extend(resultats)
            if len(resultats) < (fin - debut + 1):
                break  # derniere page

            debut = fin + 1
            page += 1

        return recoltees[:maximum]
