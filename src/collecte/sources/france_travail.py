"""Adaptateur France Travail — enveloppe `ClientFranceTravail` pour satisfaire
le protocole `Source` commun aux plateformes.

`collecte.client.ClientFranceTravail` gérait déjà l'authentification OAuth2,
le cache disque et la pagination avant l'ouverture aux sources multiples :
cette classe ne fait qu'exposer ce comportement existant sous l'interface
commune, sans dupliquer sa logique.

C'est aussi ce qui corrige `scripts/veiller.py`, qui instanciait
`ClientFranceTravail()` sans les identifiants requis par son constructeur —
une régression restée invisible tant que `--lancer` n'avait pas été exercé en
pratique (voir la note en tête de `scripts/veiller.py`).
"""

from __future__ import annotations

from typing import Any

from collecte.client import CacheReponses, ClientFranceTravail, Requete
from collecte.normalisation import Offre, depuis_reponse_api


class SourceFranceTravail:
    """Implémente le protocole `collecte.sources.Source`."""

    nom = "france_travail"

    def __init__(
        self,
        client_id: str | None,
        client_secret: str | None,
        scope: str = "api_offresdemploiv2 o2dsoffre",
        cache: CacheReponses | None = None,
        session: Any = None,
    ) -> None:
        self._disponible = bool(client_id and client_secret)
        # Construit le client seulement si les identifiants sont presents :
        # ClientFranceTravail accepterait des chaines vides sans se plaindre
        # a la construction, et l'echec ne surviendrait qu'au premier appel
        # reseau, loin de la cause reelle.
        self._client: ClientFranceTravail | None = None
        if self._disponible:
            self._client = ClientFranceTravail(
                client_id or "",
                client_secret or "",
                scope=scope,
                cache=cache,
                session=session,
            )

    @property
    def disponible(self) -> bool:
        return self._disponible

    @property
    def appels_consommes(self) -> int:
        return self._client.appels_consommes if self._client else 0

    def collecter(self, mots_cles: str, maximum: int = 100, **options: Any) -> list[Offre]:
        if self._client is None:
            raise RuntimeError(
                "SourceFranceTravail indisponible : FT_CLIENT_ID/FT_CLIENT_SECRET absents"
            )

        requete = Requete(
            mots_cles=mots_cles or None,
            code_rome=options.get("code_rome"),
            departement=options.get("departement"),
            type_contrat=options.get("type_contrat"),
            publiee_depuis=options.get("publiee_depuis"),
        )
        brutes = self._client.collecter(requete, maximum=maximum)
        return [depuis_reponse_api(b) for b in brutes]
