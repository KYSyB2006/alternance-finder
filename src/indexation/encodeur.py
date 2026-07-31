"""Encodage des textes en vecteurs.

L'encodeur est défini comme une interface plutôt que comme une classe unique,
pour trois raisons concrètes :

1. Le choix du modèle n'est arrêté qu'au jalon J8, après comparaison sur le jeu
   annoté. Le reste de la chaîne ne doit pas dépendre de cette décision.
2. Les tests doivent tourner sans télécharger 500 Mo de poids ni disposer d'un
   GPU. `EncodeurDeterministe` remplit ce rôle.
3. Changer de modèle plus tard ne doit toucher qu'un fichier.

Les vecteurs sont systématiquement normalisés à la norme 1. Avec des vecteurs
unitaires, similarité cosinus et produit scalaire coïncident, ce qui laisse
libre le choix de l'opérateur côté PostgreSQL sans changer les résultats.
"""

from __future__ import annotations

import hashlib
import logging
import math
from collections.abc import Sequence
from typing import Protocol, runtime_checkable

logger = logging.getLogger(__name__)


@runtime_checkable
class Encodeur(Protocol):
    """Contrat minimal attendu par le reste de la chaîne."""

    @property
    def dimension(self) -> int:
        """Taille des vecteurs produits. Doit correspondre à la colonne SQL."""

    @property
    def nom(self) -> str:
        """Identifiant du modèle, consigné pour la traçabilité des mesures."""

    def encoder(self, textes: Sequence[str]) -> list[list[float]]:
        """Encode un lot de textes. L'ordre de sortie suit celui de l'entrée."""


def normaliser_vecteur(vecteur: Sequence[float]) -> list[float]:
    """Ramène un vecteur à la norme 1.

    Un vecteur nul est renvoyé tel quel : le diviser produirait des NaN qui se
    propageraient silencieusement jusque dans l'index, où ils fausseraient
    toutes les distances sans lever d'erreur.
    """
    norme = math.sqrt(sum(x * x for x in vecteur))
    if norme == 0.0:
        return list(vecteur)
    return [x / norme for x in vecteur]


class DimensionIncoherente(ValueError):
    """Le modèle ne produit pas la dimension attendue par le schéma SQL."""


class EncodeurTransformers:
    """Encodeur réel, adossé à `sentence-transformers`.

    L'import est différé au premier usage : le module met plusieurs secondes à
    se charger et tire torch avec lui. Rien de tout cela n'est nécessaire pour
    les parties de la chaîne qui ne font pas d'encodage.
    """

    def __init__(
        self,
        nom_modele: str = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
        taille_lot: int = 64,
        dimension_attendue: int | None = 384,
    ) -> None:
        self._nom = nom_modele
        self._taille_lot = taille_lot
        self._dimension_attendue = dimension_attendue
        self._modele = None

    @property
    def nom(self) -> str:
        return self._nom

    def _charger(self):
        if self._modele is None:
            try:
                from sentence_transformers import SentenceTransformer
            except ImportError as erreur:  # pragma: no cover
                raise ImportError(
                    "sentence-transformers absent : pip install sentence-transformers"
                ) from erreur
            logger.info("chargement du modele %s", self._nom)
            self._modele = SentenceTransformer(self._nom)

            obtenue = self._modele.get_sentence_embedding_dimension()
            if self._dimension_attendue and obtenue != self._dimension_attendue:
                raise DimensionIncoherente(
                    f"le modele {self._nom} produit des vecteurs de dimension {obtenue}, "
                    f"mais la colonne SQL attend {self._dimension_attendue}. "
                    f"Adapter la migration (vector({obtenue})) ou changer de modele."
                )
        return self._modele

    @property
    def dimension(self) -> int:
        return int(self._charger().get_sentence_embedding_dimension())

    def encoder(self, textes: Sequence[str]) -> list[list[float]]:
        if not textes:
            return []
        modele = self._charger()
        vecteurs = modele.encode(
            list(textes),
            batch_size=self._taille_lot,
            normalize_embeddings=True,
            show_progress_bar=False,
            convert_to_numpy=True,
        )
        return [[float(x) for x in v] for v in vecteurs]


class EncodeurDeterministe:
    """Encodeur de substitution, sans modèle ni réseau.

    Produit un vecteur reproductible à partir du hachage du texte. Il ne porte
    évidemment aucune sémantique — deux textes proches ne donnent pas des
    vecteurs proches — mais il suffit à valider tout ce qui l'entoure :
    lots, reprise après interruption, écriture en base, cohérence des
    dimensions.

    À n'utiliser qu'en test. Le confondre avec un vrai encodeur donnerait des
    résultats de recherche aléatoires, d'où le nom explicite.
    """

    def __init__(self, dimension: int = 384) -> None:
        self._dimension = dimension

    @property
    def nom(self) -> str:
        return f"deterministe-{self._dimension}"

    @property
    def dimension(self) -> int:
        return self._dimension

    def encoder(self, textes: Sequence[str]) -> list[list[float]]:
        vecteurs = []
        for texte in textes:
            graine = hashlib.sha256(texte.encode("utf-8")).digest()
            # On etire le hachage jusqu'a la dimension voulue.
            octets = bytearray()
            compteur = 0
            while len(octets) < self._dimension * 2:
                octets.extend(hashlib.sha256(graine + bytes([compteur])).digest())
                compteur += 1
            brut = [
                (octets[2 * i] * 256 + octets[2 * i + 1]) / 65535.0 - 0.5
                for i in range(self._dimension)
            ]
            vecteurs.append(normaliser_vecteur(brut))
        return vecteurs
