"""Normalisation des offres et calcul de l'empreinte de déduplication.

Ce module ne dépend ni du réseau ni de la base : il est entièrement testable
hors ligne, et c'est voulu. La déduplication est la brique dont dépend la
qualité de tout le reste — si elle est fausse, le corpus est pollué et aucune
mesure ne veut plus rien dire.

Choix retenu : l'empreinte porte sur le triplet (intitulé, entreprise, commune).
Ni la description, ni la date, ni l'identifiant source n'y entrent, parce que
c'est précisément ce qui varie entre deux republications de la même offre.
"""

from __future__ import annotations

import hashlib
import html
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

# Les balises HTML apparaissent régulièrement dans les descriptions.
_BALISE_HTML = re.compile(r"<[^>]+>")
# Tout ce qui n'est ni lettre, ni chiffre, ni espace devient un espace.
_NON_ALPHANUM = re.compile(r"[^\w\s]", re.UNICODE)
_ESPACES = re.compile(r"\s+")


def retirer_accents(texte: str) -> str:
    """Décompose puis retire les diacritiques.

    « Développeur » et « Developpeur » doivent produire la même empreinte :
    les offres republiées à la main perdent souvent leurs accents.
    """
    decompose = unicodedata.normalize("NFD", texte)
    return "".join(c for c in decompose if unicodedata.category(c) != "Mn")


def nettoyer_html(texte: str | None) -> str:
    """Retire le balisage et décode les entités, en préservant le texte naturel.

    À distinguer de `normaliser` : ici on garde la casse, les accents et la
    ponctuation, parce que ce texte part vers le modèle d'encodage. Un encodeur
    exploite ces signaux — « Data Analyst » et « data analyst » ne sont pas
    strictement équivalents pour lui, et la ponctuation porte la structure des
    phrases.

    En revanche les balises doivent disparaître : « <p> » deviendrait un jeton
    à part entière et diluerait le vecteur sans rien apporter de sémantique.
    Les descriptions de l'API contiennent systématiquement du HTML.
    """
    if not texte:
        return ""
    sans_balises = _BALISE_HTML.sub(" ", texte)
    decode = html.unescape(sans_balises)  # &nbsp; &eacute; &amp;…
    decode = decode.replace("\xa0", " ")  # espace insécable
    return _ESPACES.sub(" ", decode).strip()


def normaliser(texte: str | None) -> str:
    """Forme canonique d'un champ texte, utilisée pour l'empreinte.

    Minuscules, sans accents, sans HTML, sans ponctuation, espaces normalisés.
    Renvoie une chaîne vide pour None afin que l'empreinte reste calculable
    même si l'entreprise n'est pas renseignée — cas fréquent sur les offres
    déposées par des cabinets de recrutement.
    """
    if not texte:
        return ""
    t = _BALISE_HTML.sub(" ", texte)
    t = retirer_accents(t).lower()
    t = _NON_ALPHANUM.sub(" ", t)
    return _ESPACES.sub(" ", t).strip()


def calculer_empreinte(intitule: str | None, entreprise: str | None, commune: str | None) -> str:
    """SHA-256 du triplet normalisé, séparé par un caractère absent des champs.

    Le séparateur « | » ne peut pas apparaître après normalisation (il est
    supprimé comme ponctuation), donc aucune collision par concaténation
    ambiguë n'est possible : ("ab", "c") et ("a", "bc") restent distincts.
    """
    graine = "|".join((normaliser(intitule), normaliser(entreprise), normaliser(commune)))
    return hashlib.sha256(graine.encode("utf-8")).hexdigest()


def _texte(valeur: Any) -> str | None:
    if valeur is None:
        return None
    return str(valeur).strip() or None


def _date_iso(valeur: Any) -> datetime | None:
    if not valeur:
        return None
    brut = str(valeur).replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(brut)
    except ValueError:
        return None


@dataclass
class Offre:
    """Offre normalisée, prête à être insérée en base."""

    source_id: str
    intitule: str
    empreinte: str = field(init=False)
    # Plateforme d'origine. Valeur par defaut pour ne pas casser les appels
    # existants — l'ajout d'une source ne doit pas obliger a reecrire ceux qui
    # n'en utilisent qu'une.
    source: str = "france_travail"
    description: str | None = None
    entreprise: str | None = None
    code_rome: str | None = None
    type_contrat: str | None = None
    commune: str | None = None
    code_postal: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    date_publication: datetime | None = None
    # URL de candidature directe. Volontairement None plutot qu'une chaine
    # vide quand la source n'en fournit pas : inventer un lien qui ne mene
    # nulle part serait pire que ne pas en afficher.
    url: str | None = None

    def __post_init__(self) -> None:
        self.empreinte = calculer_empreinte(self.intitule, self.entreprise, self.commune)

    def texte_a_encoder(self) -> str:
        """Texte soumis au modèle d'encodage.

        L'intitulé vient en tête parce qu'il porte l'essentiel du signal
        sémantique, alors que la description contient beaucoup de passages
        génériques (« rejoignez une équipe dynamique ») qui diluent le vecteur.

        Le HTML est retiré ici et pas ailleurs : c'est le dernier point de
        passage avant le modèle. La troncature intervient après nettoyage,
        sinon on couperait au milieu d'une balise et le compte de caractères
        utiles serait faussé.
        """
        morceaux = [nettoyer_html(self.intitule)]
        if self.description:
            morceaux.append(nettoyer_html(self.description)[:1500])
        return "\n".join(m for m in morceaux if m)


def depuis_reponse_api(brut: dict[str, Any]) -> Offre:
    """Convertit une offre du format France Travail vers notre modèle.

    Toute la connaissance du format externe est concentrée ici : si l'API
    change, un seul endroit est à corriger.
    """
    lieu = brut.get("lieuTravail") or {}
    entreprise = brut.get("entreprise") or {}
    contact = brut.get("contact") or {}
    origine = brut.get("origineOffre") or {}

    latitude = lieu.get("latitude")
    longitude = lieu.get("longitude")

    # `contact.urlPostulation` est le lien de candidature direct quand
    # l'employeur en a fourni un (environ 8 % des offres observees) ;
    # `origineOffre.urlOrigine` — la fiche France Travail elle-meme, presente
    # sur la grande majorite des offres (~74 %) — sert de repli, puisqu'on
    # peut aussi postuler depuis cette page. Verifie sur un lot reel collecte
    # le 2026-08-01 (voir data/cache/), pas devine.
    url = _texte(contact.get("urlPostulation")) or _texte(origine.get("urlOrigine"))

    return Offre(
        source_id=str(brut.get("id", "")),
        intitule=(_texte(brut.get("intitule")) or "sans intitule"),
        description=_texte(brut.get("description")),
        entreprise=_texte(entreprise.get("nom")),
        code_rome=_texte(brut.get("romeCode")),
        type_contrat=_texte(brut.get("typeContrat")),
        commune=_texte(lieu.get("libelle")),
        code_postal=_texte(lieu.get("codePostal")),
        latitude=float(latitude) if latitude not in (None, "") else None,
        longitude=float(longitude) if longitude not in (None, "") else None,
        date_publication=_date_iso(brut.get("dateCreation")),
        url=url,
    )


def dedupliquer(offres: list[Offre]) -> tuple[list[Offre], int]:
    """Retire les doublons d'un lot, en gardant la première occurrence.

    La base porte déjà une contrainte UNIQUE : ce filtre en amont évite
    simplement d'envoyer des insertions vouées à être ignorées, et permet de
    mesurer le taux de doublons intra-lot, qui est une statistique utile pour
    régler la fréquence de collecte.

    Renvoie (offres uniques, nombre de doublons écartés).
    """
    vues: set[str] = set()
    uniques: list[Offre] = []
    for offre in offres:
        if offre.empreinte in vues:
            continue
        vues.add(offre.empreinte)
        uniques.append(offre)
    return uniques, len(offres) - len(uniques)
