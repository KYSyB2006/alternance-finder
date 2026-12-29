"""Recherche d'offres : référence par mots-clés et recherche sémantique.

Les deux systèmes comparés au jalon J13 vivent ici, côte à côte et derrière la
même interface. C'est délibéré : pour qu'une comparaison soit crédible, les
systèmes doivent différer par la méthode et par rien d'autre — même corpus,
même format de sortie, même nombre de résultats.

- **S0, mots-clés** : recherche plein texte PostgreSQL en configuration
  française, avec racinisation et mots vides. C'est une référence sérieuse.
- **S1, sémantique** : plus proches voisins par distance cosinus sur les
  vecteurs.

Le score renvoyé est toujours croissant avec la pertinence, et borné entre 0 et
1, alors que PostgreSQL exprime l'un en rang `ts_rank` non borné et l'autre en
distance décroissante. Sans cette harmonisation, comparer les deux ou les
combiner plus tard demanderait des conversions à chaque appel.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any, Protocol

from stockage_vectoriel import DialecteVectoriel, dialecte_pour

from .filtres import Contraintes, extraire_criteres, satisfait

logger = logging.getLogger(__name__)


# Un résultat dont le score n'atteint pas ce plancher n'a pas de rapport
# sémantique avec la requête. Le renvoyer quand même est pire que d'en
# renvoyer moins : il occupe une place et fait douter de tout le classement.
PLANCHER_ABSOLU = 0.05

# Plancher relatif au meilleur résultat. Il s'adapte là où le plancher absolu
# ne peut pas : les échelles de score diffèrent d'un encodeur à l'autre, un
# TF-IDF lexical ne produisant pas les mêmes valeurs qu'un modèle neuronal.
# Les deux planchers sont nécessaires — le relatif seul laisserait passer du
# bruit quand le meilleur résultat est lui-même mauvais.
PLANCHER_RELATIF = 0.15


# Deux distances qui diffèrent de moins que cela sont tenues pour égales au
# moment du tri. C'est l'ordre de grandeur de l'écart entre les deux dialectes :
# pgvector range la colonne en `float4`, le repli en `float8`, et un produit
# scalaire sur 384 composantes accumule ~10⁻⁷ de différence. Sans ce palier,
# deux offres quasi ex æquo permutent selon la base utilisée — observé en
# comparant les deux dialectes sur la même requête. Le seuil reste cinq ordres
# de grandeur sous le plancher de pertinence : il ne peut pas réordonner deux
# offres réellement distinctes.
TOLERANCE_TRI = 1e-6


def ordonner_deterministe(lignes: list[tuple]) -> list[tuple]:
    """Trie des lignes `(id, …, distance)` de façon reproductible.

    Le départage se fait sur l'identifiant, et non dans le `ORDER BY` SQL :
    mesuré, ajouter `, id` au tri de la requête prive pgvector de son index
    HNSW — le plan bascule de `Index Scan` à un tri complet, et la latence
    passe de 1,8 ms constants à 5,4 ms sur 6 000 offres, en croissance avec le
    corpus. Trier les k lignes déjà rapportées coûte, lui, un temps négligeable.

    Les distances proches sont **groupées**, et non arrondies à un pas fixe.
    La première version de cette fonction quantifiait (`round(d / 1e-6)`) : deux
    valeurs distantes de 5·10⁻⁷ tombaient alors dans deux paliers différents dès
    qu'elles encadraient une frontière — c'est-à-dire une fois sur deux, ce qui
    ne réglait rien. Grouper par proximité au premier élément du groupe n'a pas
    ce défaut.
    """
    par_distance = sorted(lignes, key=lambda ligne: (float(ligne[-1]), ligne[0]))

    ordonnees: list[tuple] = []
    groupe: list[tuple] = []
    for ligne in par_distance:
        if groupe and float(ligne[-1]) - float(groupe[0][-1]) >= TOLERANCE_TRI:
            ordonnees.extend(sorted(groupe, key=lambda ligne: ligne[0]))
            groupe = []
        groupe.append(ligne)
    ordonnees.extend(sorted(groupe, key=lambda ligne: ligne[0]))
    return ordonnees


def filtrer_par_pertinence(
    resultats: list[Resultat],
    plancher_absolu: float = PLANCHER_ABSOLU,
    plancher_relatif: float = PLANCHER_RELATIF,
) -> list[Resultat]:
    """Écarte les résultats sans rapport avec la requête, et renumérote.

    Ce filtre existe à cause d'un comportement observé à l'usage : une
    contrainte sélective — un seul département, par exemple — écarte les bonnes
    offres, et la recherche complète alors jusqu'à k avec ce qui reste. Sur la
    requête « analyse de données » filtrée sur le 90, cela remontait un
    boulanger-pâtissier à 0,03 et un plombier à 0,00.

    Aucune de ces offres n'était fausse au regard du filtre : elles sont bien
    dans le 90. Elles n'avaient simplement rien à voir avec la requête. Rendre
    k résultats coûte que coûte revient à traiter le nombre comme l'objectif,
    alors que l'objectif est la pertinence — et quelques bonnes réponses valent
    mieux qu'une page remplie.

    Les rangs sont recalculés : laisser un trou dans la numérotation ferait
    croire à une perte de données plutôt qu'à un rejet volontaire.
    """
    if not resultats:
        return []

    seuil = max(plancher_absolu, resultats[0].score * plancher_relatif)
    # `Resultat` est immuable : on reconstruit plutot que d'assigner le rang.
    return [
        replace(resultat, rang=rang)
        for rang, resultat in enumerate((r for r in resultats if r.score >= seuil), 1)
    ]


def score_depuis_distance(distance: Any) -> float:
    """Convertit une distance cosinus en similarité bornée dans [0, 1].

    Le `NaN` n'est pas une hypothèse d'école : pgvector le renvoie pour tout
    vecteur nul, dont la distance cosinus divise par une norme nulle. Ce cas
    est désormais écarté à l'indexation, mais la conversion doit rester sûre
    en aval — une base indexée par une version antérieure du code peut encore
    en contenir.

    Ce qu'il faut éviter est précis : un `NaN` traversant jusqu'à la réponse
    HTTP produit `{"score": NaN}`, qui n'est pas du JSON valide et fait échouer
    l'analyse côté client, loin de l'endroit où le problème est né.

    L'écriture précédente, `max(0.0, 1.0 - distance)`, donnait déjà 0.0 par un
    heureux hasard : `max` retient son premier argument quand la comparaison
    est fausse, et toute comparaison avec `NaN` l'est. Intervertir les
    arguments aurait suffi à laisser passer le `NaN`. Une protection qui tient
    à l'ordre des arguments n'en est pas une.
    """
    valeur = float(distance)
    if valeur != valeur:  # seul NaN est différent de lui-même
        return 0.0
    return min(1.0, max(0.0, 1.0 - valeur))


class EncodeurRequete(Protocol):
    def encoder(self, textes: Sequence[str]) -> list[list[float]]: ...


@dataclass(frozen=True)
class Resultat:
    """Une offre remontée par un système de recherche."""

    offre_id: int
    intitule: str
    entreprise: str | None
    commune: str | None
    score: float
    rang: int
    # Dernier champ, avec defaut : les appels positionnels existants
    # (`Resultat(1, "x", None, None, 0.5, 1)`, tests compris) restent valides
    # sans devoir tous passer url explicitement.
    url: str | None = None

    def __str__(self) -> str:
        lieu = f" — {self.commune}" if self.commune else ""
        return f"{self.rang:>2}. [{self.score:.3f}] {self.intitule}{lieu}"


class MoteurRecherche:
    def __init__(
        self,
        connexion: Any,
        encodeur: EncodeurRequete | None = None,
        dialecte: DialecteVectoriel | None = None,
        plancher_absolu: float = PLANCHER_ABSOLU,
        plancher_relatif: float = PLANCHER_RELATIF,
    ) -> None:
        self.connexion = connexion
        self.encodeur = encodeur
        self._dialecte = dialecte
        # Reglables, parce que le bon seuil depend de l'encodeur et du corpus.
        # Les mettre a zero rend le comportement d'avant, ce qui permet de
        # mesurer ce que le plancher change plutot que de le supposer.
        self.plancher_absolu = plancher_absolu
        self.plancher_relatif = plancher_relatif

        # Un encodeur TF-IDF non ajuste passe les verifications de type mais
        # echoue a la premiere requete. Mieux vaut refuser ici : l'erreur
        # apparait alors au demarrage du service, pas devant l'utilisatrice.
        if encodeur is not None and getattr(encodeur, "ajuste", True) is False:
            raise ValueError(
                "encodeur non ajuste : appeler ajuster(corpus) avant de construire "
                "le moteur, sinon la premiere recherche echouera"
            )

    @property
    def dialecte(self) -> DialecteVectoriel:
        if self._dialecte is None:
            self._dialecte = dialecte_pour(self.connexion)
        return self._dialecte

    # ── S0 : référence par mots-clés ─────────────────────────────────────────

    def recherche_mots_cles(self, requete: str, k: int | None = 10) -> list[Resultat]:
        """Recherche plein texte française.

        `plainto_tsquery` interprète la saisie comme une conjonction de termes,
        ce qui correspond au comportement attendu d'une barre de recherche.
        Une offre qui ne contient aucun des mots ne remonte pas du tout — c'est
        exactement la limite que le sémantique doit dépasser, et il faut donc
        la laisser s'exprimer plutôt que de l'atténuer.

        `k=None` renvoie toutes les offres trouvées : PostgreSQL lit `LIMIT NULL`
        comme une absence de limite.
        """
        if not requete.strip():
            return []

        with self.connexion.cursor() as curseur:
            curseur.execute(
                "SELECT id, intitule, entreprise, commune, url, "
                "       ts_rank(recherche_tsv, plainto_tsquery('french', %s)) AS rang "
                "FROM offre "
                "WHERE recherche_tsv @@ plainto_tsquery('french', %s) "
                "ORDER BY rang DESC, id "
                "LIMIT %s",
                (requete, requete, k),
            )
            lignes = curseur.fetchall()

        # ts_rank n'est pas borne ; on ramene a [0,1] par rapport au meilleur
        # score du lot, pour rester comparable a la similarite cosinus.
        # Index 5 (et non 4) depuis l'ajout de url en avant-derniere colonne.
        meilleur = max((ligne[5] for ligne in lignes), default=0.0) or 1.0
        return [
            Resultat(
                int(i),
                intitule,
                entreprise,
                commune,
                score=float(rang) / float(meilleur),
                rang=position,
                url=url,
            )
            for position, (i, intitule, entreprise, commune, url, rang) in enumerate(lignes, 1)
        ]

    # ── S1 : recherche sémantique ────────────────────────────────────────────

    def recherche_semantique(self, requete: str, k: int = 10) -> list[Resultat]:
        """Plus proches voisins par distance cosinus.

        Contrairement à S0, toute offre du corpus est candidate : il n'y a pas
        de filtre binaire préalable. C'est ce qui permet de remonter « analyste
        décisionnel » sur une requête « data analyst », mais aussi ce qui
        impose de regarder le score — un dixième résultat peut être très
        éloigné sans que rien ne le signale.
        """
        if not requete.strip():
            return []
        if self.encodeur is None:
            raise ValueError("aucun encodeur fourni : la recherche semantique est indisponible")

        vecteur = self.encodeur.encoder([requete])[0]
        dialecte = self.dialecte

        with self.connexion.cursor() as curseur:
            curseur.execute(
                dialecte.sql_recherche("id, intitule, entreprise, commune, url"),
                dialecte.parametres_recherche(vecteur, k),
            )
            lignes = ordonner_deterministe(curseur.fetchall())

        # La distance cosinus vaut 0 pour deux vecteurs identiques et 2 a
        # l'oppose. On la convertit en similarite croissante dans [0,1].
        bruts = [
            Resultat(
                int(i),
                intitule,
                entreprise,
                commune,
                score=score_depuis_distance(distance),
                rang=position,
                url=url,
            )
            for position, (i, intitule, entreprise, commune, url, distance) in enumerate(lignes, 1)
        ]
        # Meme plancher qu'en S2, pour que les deux systemes restent
        # comparables : un ecart de pertinence entre eux doit venir de leur
        # facon de chercher, pas d'un seuil applique a l'un et pas a l'autre.
        return filtrer_par_pertinence(bruts, self.plancher_absolu, self.plancher_relatif)

    # ── S2 : hybride, règles puis vecteurs ───────────────────────────────────

    def recherche_hybride(
        self, requete: str, contraintes: Contraintes, k: int = 10, facteur: int = 5
    ) -> list[Resultat]:
        """Filtre par règles, puis classe par similarité sémantique.

        Le filtrage précède le classement : c'est ce qui garantit qu'aucune
        offre inacceptable ne remonte. En contrepartie il faut sur-échantillonner,
        puisqu'une partie des candidats sera écartée — d'où `facteur`, qui
        élargit la recherche initiale avant filtrage.

        Le compromis est réglable : un facteur trop faible renvoie moins de k
        résultats sur des contraintes sélectives, un facteur trop élevé coûte
        du temps de calcul inutile. Cinq est un point de départ raisonnable, à
        ajuster une fois le taux de rejet observé sur le vrai corpus.
        """
        if not requete.strip():
            return []

        if contraintes.est_vide():
            return self.recherche_semantique(requete, k)

        candidats = self._candidats_semantiques(requete, k * facteur)

        retenus: list[Resultat] = []
        for offre_id, intitule, entreprise, commune, description, url, distance in candidats:
            criteres = extraire_criteres(intitule, description, commune)
            if not satisfait(criteres, contraintes):
                continue
            retenus.append(
                Resultat(
                    offre_id=int(offre_id),
                    intitule=intitule,
                    entreprise=entreprise,
                    commune=commune,
                    score=score_depuis_distance(distance),
                    rang=len(retenus) + 1,
                    url=url,
                )
            )
            if len(retenus) >= k:
                break

        retenus = filtrer_par_pertinence(retenus, self.plancher_absolu, self.plancher_relatif)

        if len(retenus) < k:
            logger.info(
                "%d resultats apres filtrage sur %d candidats : augmenter facteur "
                "si le cas se repete",
                len(retenus),
                len(candidats),
            )
        return retenus

    def _candidats_semantiques(self, requete: str, limite: int) -> list[tuple]:
        """Voisins les plus proches, avec la description nécessaire au filtrage."""
        if self.encodeur is None:
            raise ValueError("aucun encodeur fourni : la recherche hybride est indisponible")

        vecteur = self.encodeur.encoder([requete])[0]
        dialecte = self.dialecte
        with self.connexion.cursor() as curseur:
            curseur.execute(
                dialecte.sql_recherche("id, intitule, entreprise, commune, description, url"),
                dialecte.parametres_recherche(vecteur, limite),
            )
            return ordonner_deterministe(curseur.fetchall())

    # ── Utilitaire de comparaison ────────────────────────────────────────────

    def comparer(
        self, requete: str, contraintes: Contraintes | None = None, k: int = 10
    ) -> dict[str, list[Resultat]]:
        """Exécute les systèmes disponibles sur la même requête.

        Sert à l'annotation à l'aveugle du jalon J11 : les résultats des
        systèmes sont fusionnés puis mélangés avant d'être présentés, pour que
        le jugement ne soit pas influencé par la provenance.
        """
        systemes: dict[str, list[Resultat]] = {"S0": self.recherche_mots_cles(requete, k)}
        if self.encodeur is not None:
            systemes["S1"] = self.recherche_semantique(requete, k)
            if contraintes is not None and not contraintes.est_vide():
                systemes["S2"] = self.recherche_hybride(requete, contraintes, k)
        return systemes
