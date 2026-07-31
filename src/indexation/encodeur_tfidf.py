"""Encodeur TF-IDF sur n-grammes de caractères.

Pourquoi ce module existe alors que le projet vise des plongements neuronaux :

1. **Il fonctionne hors ligne et s'installe en quelques secondes**, là où
   sentence-transformers tire PyTorch et télécharge des centaines de mégaoctets
   de poids. Cela permet de tester l'interface et la chaîne complète sans
   attendre.
2. **Il constitue une troisième référence honnête** dans l'évaluation. Entre
   S0, qui exige la présence littérale des mots, et S1 neuronal, TF-IDF sur
   n-grammes de caractères occupe un terrain intermédiaire utile : il tolère
   les variantes morphologiques et les fautes de frappe, sans comprendre le
   sens.

Ce qu'il ne sait pas faire, et qu'il faut garder en tête en lisant ses
résultats : rapprocher « data analyst » de « analyste décisionnel ». Ces
expressions ne partagent presque aucune sous-chaîne, donc leur similarité
restera faible. C'est précisément l'écart que le modèle neuronal doit combler,
et le comparer à cette référence rendra son apport mesurable.

Contrairement aux autres encodeurs, celui-ci doit être **ajusté sur le corpus**
avant usage : son vocabulaire dépend des textes vus.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence

logger = logging.getLogger(__name__)


class EncodeurNonAjuste(RuntimeError):
    """Encodage demandé avant l'ajustement sur le corpus."""


class EncodeurTfidf:
    """TF-IDF sur n-grammes de caractères, réduit par SVD à une dimension fixe.

    La réduction de dimension n'est pas cosmétique : elle permet de stocker les
    vecteurs dans la même colonne `vector(n)` que les plongements neuronaux, et
    donc de réutiliser l'index et tout le code de recherche sans rien changer.
    Un TF-IDF brut produirait des vecteurs creux de plusieurs milliers de
    dimensions, incompatibles avec ce schéma.
    """

    def __init__(self, dimension: int = 384, plage_ngrammes: tuple[int, int] = (3, 5)) -> None:
        self._dimension = dimension
        self._plage = plage_ngrammes
        self._vectoriseur = None
        self._reducteur = None
        self._ajuste = False

    @property
    def nom(self) -> str:
        return f"tfidf-char{self._plage[0]}{self._plage[1]}-svd{self._dimension}"

    @property
    def dimension(self) -> int:
        return self._dimension

    @property
    def ajuste(self) -> bool:
        return self._ajuste

    def ajuster(self, corpus: Sequence[str]) -> EncodeurTfidf:
        """Apprend le vocabulaire et la projection sur le corpus fourni.

        À rappeler si le corpus change substantiellement : un vocabulaire figé
        sur 100 offres représentera mal un corpus qui en compte 5 000.
        """
        from sklearn.decomposition import TruncatedSVD
        from sklearn.feature_extraction.text import TfidfVectorizer

        if not corpus:
            raise ValueError("corpus vide : impossible d'ajuster l'encodeur")

        self._vectoriseur = TfidfVectorizer(
            analyzer="char_wb",  # n-grammes bornes aux mots : tolere les variantes
            ngram_range=self._plage,
            min_df=1,
            sublinear_tf=True,  # attenue l'effet des repetitions
            lowercase=True,
            strip_accents="unicode",  # « données » et « donnees » se rejoignent
        )
        matrice = self._vectoriseur.fit_transform(corpus)

        # La SVD ne peut pas produire plus de composantes que de documents
        # ou de traits disponibles ; on s'aligne sur la contrainte reelle.
        composantes = min(self._dimension, matrice.shape[0] - 1, matrice.shape[1] - 1)
        composantes = max(composantes, 1)
        if composantes < self._dimension:
            logger.warning(
                "corpus trop petit pour %d dimensions : reduction a %d, "
                "les vecteurs seront completes par des zeros",
                self._dimension,
                composantes,
            )

        self._reducteur = TruncatedSVD(n_components=composantes, random_state=0)
        self._reducteur.fit(matrice)
        self._ajuste = True
        logger.info(
            "encodeur ajuste sur %d documents, %d traits, %d composantes",
            len(corpus),
            matrice.shape[1],
            composantes,
        )
        return self

    def encoder(self, textes: Sequence[str]) -> list[list[float]]:
        if not textes:
            return []
        if not self._ajuste:
            raise EncodeurNonAjuste(
                "appeler ajuster(corpus) avant encoder() : le vocabulaire TF-IDF "
                "depend des textes vus"
            )

        import numpy as np

        matrice = self._vectoriseur.transform(list(textes))
        reduits = self._reducteur.transform(matrice)

        # Complement par des zeros si la SVD a produit moins de composantes que
        # la dimension cible, pour rester compatible avec la colonne SQL.
        if reduits.shape[1] < self._dimension:
            complement = np.zeros((reduits.shape[0], self._dimension - reduits.shape[1]))
            reduits = np.hstack([reduits, complement])

        vecteurs = []
        for ligne in reduits:
            norme = float(np.linalg.norm(ligne))
            if norme == 0.0:
                vecteurs.append([0.0] * self._dimension)
            else:
                vecteurs.append([float(x) for x in (ligne / norme)])
        return vecteurs
