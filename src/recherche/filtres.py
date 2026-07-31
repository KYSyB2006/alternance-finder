"""Extraction par règles et filtrage dur — la composante symbolique de S2.

C'est ici que le système cesse d'être purement statistique. Certains critères
d'une recherche d'alternance ne se négocient pas : un contrat en apprentissage
quand on cherche une professionnalisation ne devient pas acceptable parce que
la description « ressemble » à ce qu'on cherche. Un modèle vectoriel, lui,
n'a aucune notion de contrainte dure — il ne connaît que des degrés de
proximité.

D'où l'architecture retenue : les règles filtrent, le vecteur classe. L'ordre
importe. Filtrer avant de classer garantit qu'aucun résultat inacceptable ne
remonte ; classer puis filtrer laisserait des trous dans la liste finale, et
il faudrait sur-échantillonner à l'aveugle pour les combler.

Le parti pris sur l'extraction : en cas d'ambiguïté, ne rien affirmer. Un champ
laissé à None signifie « non déterminé » et l'offre reste candidate. Le coût
d'un faux négatif — écarter une offre pertinente sur une lecture erronée — est
bien supérieur à celui d'un faux positif, que l'utilisatrice écarte d'un
coup d'œil.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from enum import Enum


class Rythme(str, Enum):
    """Type de contrat en alternance."""

    APPRENTISSAGE = "apprentissage"
    PROFESSIONNALISATION = "professionnalisation"


def _sans_accents(texte: str) -> str:
    decompose = unicodedata.normalize("NFD", texte)
    return "".join(c for c in decompose if unicodedata.category(c) != "Mn").lower()


# ── Motifs d'extraction ──────────────────────────────────────────────────────

_APPRENTISSAGE = re.compile(r"\b(?:apprentissage|apprenti\w*|contrat d apprentissage)\b")
_PROFESSIONNALISATION = re.compile(r"\b(?:professionnalisation|pro\b|contrat pro)\b")

# « Bac+3 », « bac + 3 », « bac plus 3 »
_BAC_PLUS = re.compile(r"\bbac\s*(?:\+|plus)\s*(\d)\b")
# Diplômes courants, associés à leur niveau
_DIPLOMES = (
    (re.compile(r"\b(?:doctorat|these)\b"), 8),
    (re.compile(r"\b(?:master|ingenieur|mastere|msc|m2|m1)\b"), 5),
    (re.compile(r"\b(?:licence|bachelor|l3)\b"), 3),
    (re.compile(r"\b(?:bts|dut|but|deug)\b"), 2),
)

# « 3 semaines en entreprise / 1 semaine en cours », « 2 jours par semaine »
_ALTERNANCE_SEMAINES = re.compile(r"(\d+)\s*semaines?\s*(?:en\s+)?(?:entreprise|ecole|cours)")
_ALTERNANCE_JOURS = re.compile(r"(\d+)\s*jours?\s*(?:par|\/)\s*semaine")

# Départements : « 90 - BELFORT », « (75) », « Belfort (90) »
_DEPARTEMENT = re.compile(r"\b(\d{2}|2[AB])\b")

_MOTS_ALTERNANCE = re.compile(r"\b(?:alternance|alternant\w*|apprentissage|apprenti\w*)\b")


@dataclass(frozen=True)
class CriteresOffre:
    """Ce que les règles ont pu déterminer d'une offre.

    Chaque champ vaut None quand l'information n'a pas été trouvée de façon
    fiable — ce qui est fréquent et normal : les descriptions sont rédigées
    librement.
    """

    est_alternance: bool = False
    rythme: Rythme | None = None
    niveau_requis: int | None = None  # en années après le bac
    departement: str | None = None
    jours_entreprise: int | None = None

    def resume(self) -> str:
        morceaux = []
        if self.rythme:
            morceaux.append(self.rythme.value)
        if self.niveau_requis:
            morceaux.append(f"bac+{self.niveau_requis}")
        if self.departement:
            morceaux.append(f"dep. {self.departement}")
        return " · ".join(morceaux) if morceaux else "criteres non determines"


def extraire_criteres(
    intitule: str | None, description: str | None = None, commune: str | None = None
) -> CriteresOffre:
    """Applique les règles d'extraction sur le texte d'une offre.

    L'intitulé et la description sont analysés ensemble : le rythme figure
    souvent dans l'un, le niveau dans l'autre.
    """
    texte = _sans_accents(" ".join(filter(None, (intitule, description))))

    # Rythme : si les deux types sont mentionnes, on ne tranche pas. Une offre
    # qui dit « apprentissage ou professionnalisation » accepte les deux, et
    # forcer un choix ecarterait l'offre a tort dans un cas sur deux.
    apprentissage = bool(_APPRENTISSAGE.search(texte))
    professionnalisation = bool(_PROFESSIONNALISATION.search(texte))
    if apprentissage and not professionnalisation:
        rythme = Rythme.APPRENTISSAGE
    elif professionnalisation and not apprentissage:
        rythme = Rythme.PROFESSIONNALISATION
    else:
        rythme = None

    # L'alternance recouvre en droit deux contrats : apprentissage et
    # professionnalisation. Reconnaitre un rythme suffit donc a conclure, et
    # cette clause n'est pas cosmetique : le mot « alternance » n'apparait pas
    # dans « Contrat de professionnalisation - Data Analyst », qui etait donc
    # ecarte par --alternance alors que le module lui attribuait pourtant le
    # rythme PROFESSIONNALISATION. Le filtre contredisait ainsi sa propre
    # extraction, et supprimait en silence une categorie entiere de contrats —
    # y compris des mesures d'evaluation, ou l'absence ne se voit pas.
    est_alternance = bool(_MOTS_ALTERNANCE.search(texte)) or rythme is not None

    niveau = _extraire_niveau(texte)
    jours = _extraire_jours(texte)
    departement = _extraire_departement(commune or "")

    return CriteresOffre(
        est_alternance=est_alternance,
        rythme=rythme,
        niveau_requis=niveau,
        departement=departement,
        jours_entreprise=jours,
    )


def _extraire_niveau(texte: str) -> int | None:
    """Niveau d'études en années après le bac.

    « Bac+3 » prime sur le nom du diplôme : c'est plus explicite, et une offre
    mentionnant « licence ou bac+3 » donne la même valeur de toute façon. En
    cas de plusieurs diplômes cités (« BTS, DUT ou licence »), on retient le
    plus bas : c'est le seuil d'accès réel.
    """
    correspondance = _BAC_PLUS.search(texte)
    if correspondance:
        return int(correspondance.group(1))

    niveaux = [niveau for motif, niveau in _DIPLOMES if motif.search(texte)]
    return min(niveaux) if niveaux else None


def _extraire_jours(texte: str) -> int | None:
    correspondance = _ALTERNANCE_JOURS.search(texte)
    if correspondance:
        jours = int(correspondance.group(1))
        return jours if 1 <= jours <= 6 else None
    return None


def _extraire_departement(commune: str) -> str | None:
    """Le libellé de l'API est de la forme « 90 - BELFORT »."""
    correspondance = _DEPARTEMENT.search(commune)
    return correspondance.group(1) if correspondance else None


# ── Filtrage ─────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Contraintes:
    """Critères durs exprimés par l'utilisatrice.

    Un champ à None signifie « peu importe ». Aucune contrainte n'est imposée
    par défaut : le filtrage doit être un choix explicite, sinon on écarte
    silencieusement des offres que l'utilisatrice n'a jamais demandé d'exclure.
    """

    alternance_uniquement: bool = False
    rythme: Rythme | None = None
    niveau_maximum: int | None = None  # niveau dont on dispose
    departements: frozenset[str] | None = None

    def est_vide(self) -> bool:
        return (
            not self.alternance_uniquement
            and self.rythme is None
            and self.niveau_maximum is None
            and not self.departements
        )


def satisfait(criteres: CriteresOffre, contraintes: Contraintes) -> bool:
    """Détermine si une offre passe le filtre.

    Règle générale : une information manquante ne disqualifie pas. Si le niveau
    requis n'a pas pu être extrait, l'offre reste candidate même quand une
    contrainte de niveau existe — on ne peut pas écarter sur une lecture qu'on
    n'a pas su faire.

    L'exception est `alternance_uniquement` : là, l'absence de tout marqueur
    d'alternance est en soi un signal négatif suffisamment fort, car ces offres
    l'annoncent systématiquement dans leur intitulé.
    """
    if contraintes.alternance_uniquement and not criteres.est_alternance:
        return False

    # Chaque condition suit le meme schema : la contrainte existe, le critere
    # a pu etre extrait, et les deux sont incompatibles. Une information non
    # extraite laisse donc systematiquement passer l'offre.
    if (
        contraintes.rythme is not None
        and criteres.rythme is not None
        and criteres.rythme != contraintes.rythme
    ):
        return False

    if (
        contraintes.niveau_maximum is not None
        and criteres.niveau_requis is not None
        and criteres.niveau_requis > contraintes.niveau_maximum
    ):
        return False

    if (
        contraintes.departements
        and criteres.departement is not None
        and criteres.departement not in contraintes.departements
    ):
        return False

    return True
