"""Accès au modèle de langage.

Le modèle est derrière un protocole, comme `Juge` dans l'agent de
qualification : le reste du code demande une réponse à « un modèle », sans
savoir lequel. Les tests utilisent un faux modèle, et passer d'Ollama à une
API hébergée ne demandera qu'une nouvelle classe ici.
"""

from __future__ import annotations

from typing import Any, Protocol

import requests

Message = dict[str, str]


class ModeleIndisponible(RuntimeError):
    """Le modèle n'a pas pu répondre. Le message dit quoi faire."""


class ModeleLangage(Protocol):
    def generer(self, messages: list[Message]) -> str: ...


class ClientOllama:
    """Modèle local servi par Ollama : gratuit, et rien ne quitte la machine."""

    def __init__(
        self,
        modele: str = "gemma3:4b",
        url: str = "http://localhost:11434",
        # Large : le premier appel charge le modèle en mémoire.
        delai: float = 180.0,
        session: Any = None,
    ) -> None:
        self.modele = modele
        self.url = url.rstrip("/")
        self.delai = delai
        self._session = session or requests.Session()

    def generer(self, messages: list[Message]) -> str:
        corps = {
            "model": self.modele,
            "messages": messages,
            "stream": False,
            "options": {
                # On veut une réponse fidèle aux sources, pas créative.
                "temperature": 0,
                # Fenêtre de contexte, en jetons. Un prompt plus long que la
                # fenêtre peut être tronqué : des offres disparaîtraient.
                "num_ctx": 8192,
            },
        }
        try:
            reponse = self._session.post(f"{self.url}/api/chat", json=corps, timeout=self.delai)
        except requests.ConnectionError as erreur:
            raise ModeleIndisponible(
                f"Ollama ne répond pas sur {self.url} : lancer l'application Ollama."
            ) from erreur
        except requests.Timeout as erreur:
            raise ModeleIndisponible(
                f"Aucune réponse en {self.delai:.0f} s : essayer un modèle plus petit."
            ) from erreur

        if reponse.status_code == 404:
            raise ModeleIndisponible(f"Modèle absent : ollama pull {self.modele}")
        if reponse.status_code != 200:
            # Le corps dit pourquoi (mémoire insuffisante, le plus souvent) :
            # sans lui, « 500 » ne permet pas d'agir.
            raise ModeleIndisponible(
                f"Ollama a répondu {reponse.status_code} : {reponse.text.strip()[:500]}"
            )
        try:
            return reponse.json()["message"]["content"].strip()
        except (ValueError, KeyError, TypeError, AttributeError) as erreur:
            raise ModeleIndisponible("Réponse d'Ollama illisible.") from erreur
