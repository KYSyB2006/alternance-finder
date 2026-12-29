"""Service HTTP de recherche.

Le service est volontairement mince : il traduit une requête HTTP en appel au
moteur et rien de plus. Toute la logique reste dans `recherche/`, ce qui permet
de la tester sans serveur et de la réutiliser depuis la ligne de commande ou
un carnet d'analyse.

Point d'architecture important : l'encodeur et la connexion sont injectés au
démarrage plutôt que créés à chaque requête. Charger un modèle d'encodage prend
plusieurs secondes — le faire par requête rendrait le service inutilisable.
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from evaluation.annotation import DepotAnnotations, constituer_lot
from recherche.filtres import Contraintes, Rythme
from recherche.moteur import MoteurRecherche

logger = logging.getLogger(__name__)

# Rempli au démarrage par `configurer`, consommé par la dépendance.
_etat: dict[str, Any] = {"moteur": None}


def configurer(
    moteur: MoteurRecherche,
    corpus: int | None = None,
    index_vectoriel: bool | None = None,
    connexion: Any = None,
) -> None:
    """Injecte le moteur et le contexte affiché par la sonde de santé.

    `corpus` et `index_vectoriel` ne servent pas au fonctionnement mais à
    l'interprétation : l'interface les affiche pour qu'on sache toujours sur
    quoi portent les résultats qu'on regarde.

    `connexion` n'est requise que pour l'annotation, qui écrit en base. La
    recherche s'en passe : le service reste utilisable en lecture seule si elle
    n'est pas fournie, et les routes d'annotation répondent alors 503 plutôt
    que d'échouer en cours d'écriture.
    """
    _etat["moteur"] = moteur
    _etat["corpus"] = corpus
    _etat["index_vectoriel"] = index_vectoriel
    _etat["connexion"] = connexion


def obtenir_moteur() -> MoteurRecherche:
    moteur = _etat.get("moteur")
    if moteur is None:
        raise HTTPException(
            status_code=503,
            detail="moteur non configure : appeler configurer() au demarrage",
        )
    return moteur


def obtenir_depot_annotations() -> DepotAnnotations:
    connexion = _etat.get("connexion")
    if connexion is None:
        raise HTTPException(
            status_code=503,
            detail="annotation indisponible : aucune connexion fournie au demarrage",
        )
    return DepotAnnotations(connexion)


class ResultatSortie(BaseModel):
    offre_id: int
    intitule: str
    entreprise: str | None = None
    commune: str | None = None
    score: float = Field(..., ge=0.0, le=1.0)
    rang: int
    url: str | None = None


class ReponseRecherche(BaseModel):
    requete: str
    systeme: str
    nombre: int
    resultats: list[ResultatSortie]


@asynccontextmanager
async def cycle_de_vie(app: FastAPI):
    logger.info("service pret")
    yield
    logger.info("arret du service")


app = FastAPI(
    title="Recherche d'offres d'alternance",
    description="Recherche sémantique et filtres symboliques sur les offres collectées.",
    version="0.1.0",
    lifespan=cycle_de_vie,
)


@app.get("/", include_in_schema=False)
def page_accueil() -> FileResponse:
    """Interface de recherche.

    Servie par le même processus que l'API : une page statique sans dépendance
    ni étape de construction. C'est le choix le plus robuste ici — chaque outil
    supplémentaire à installer est une occasion d'échouer avant d'avoir pu
    essayer quoi que ce soit.
    """
    return FileResponse(Path(__file__).parent / "statique" / "index.html")


@app.get("/sante")
def sante() -> dict[str, Any]:
    """Sonde de disponibilité, enrichie de ce qui change l'interprétation.

    Distingue « le service répond » de « le service est utilisable » : un
    moteur non configuré rend le service joignable mais incapable de répondre.

    Les informations sur le corpus et l'encodeur sont exposées parce que juger
    des résultats sans savoir quel encodeur les a produits mène à des
    conclusions fausses — typiquement conclure que le sémantique est mauvais
    alors qu'on mesurait un repli lexical.
    """
    moteur = _etat.get("moteur")
    reponse: dict[str, Any] = {"statut": "ok", "moteur_configure": moteur is not None}
    if moteur is None:
        return reponse

    encodeur = getattr(moteur, "encodeur", None)
    reponse["encodeur"] = getattr(encodeur, "nom", None) if encodeur else None
    reponse["corpus"] = _etat.get("corpus")
    reponse["index_vectoriel"] = _etat.get("index_vectoriel")
    return reponse


@app.get("/recherche", response_model=ReponseRecherche)
def rechercher(
    q: str = Query(..., min_length=1, description="Requête en langage naturel"),
    systeme: str = Query("S1", pattern="^(S0|S1|S2)$"),
    k: int = Query(10, ge=1, le=100),
    alternance_uniquement: bool = Query(False),
    rythme: str | None = Query(None, pattern="^(apprentissage|professionnalisation)$"),
    niveau_maximum: int | None = Query(None, ge=1, le=8),
    departements: str | None = Query(None, description="Codes séparés par des virgules"),
    moteur: MoteurRecherche = Depends(obtenir_moteur),
) -> ReponseRecherche:
    """Recherche d'offres.

    Le paramètre `systeme` expose les trois approches comparées, plutôt que de
    n'offrir que la meilleure. C'est ce qui rend l'évaluation reproductible
    depuis l'extérieur : n'importe qui peut rejouer la comparaison.
    """
    contraintes = Contraintes(
        alternance_uniquement=alternance_uniquement,
        rythme=Rythme(rythme) if rythme else None,
        niveau_maximum=niveau_maximum,
        departements=frozenset(d.strip() for d in departements.split(",") if d.strip())
        if departements
        else None,
    )

    try:
        if systeme == "S0":
            resultats = moteur.recherche_mots_cles(q, k)
        elif systeme == "S1":
            resultats = moteur.recherche_semantique(q, k)
        else:
            resultats = moteur.recherche_hybride(q, contraintes, k)
    except ValueError as erreur:
        # Typiquement : encodeur absent alors que S1 ou S2 est demande.
        raise HTTPException(status_code=503, detail=str(erreur)) from erreur

    return ReponseRecherche(
        requete=q,
        systeme=systeme,
        nombre=len(resultats),
        resultats=[ResultatSortie(**vars(r)) for r in resultats],
    )


@app.get("/comparer")
def comparer(
    q: str = Query(..., min_length=1),
    k: int = Query(10, ge=1, le=50),
    alternance_uniquement: bool = Query(False),
    niveau_maximum: int | None = Query(None, ge=1, le=8),
    departements: str | None = Query(None),
    moteur: MoteurRecherche = Depends(obtenir_moteur),
) -> dict[str, Any]:
    """Renvoie les résultats de tous les systèmes disponibles, provenance comprise.

    Point d'entrée de la **comparaison**, pas de l'annotation : ici la
    provenance est l'information utile, et la réponse la donne explicitement
    (`{"systemes": {"S0": …, "S1": …}}`).

    À ne pas confondre avec `/annotation/lot`, qui sert le jugement à l'aveugle
    et où la fusion, le dédoublonnage et le mélange se font **côté serveur**.
    Cette docstring a décrit un temps un mélange « côté client » : c'est la
    conception qui a été abandonnée, précisément parce qu'un mélange côté
    navigateur laisse la provenance lisible dans l'inspecteur réseau.
    """
    contraintes = Contraintes(
        alternance_uniquement=alternance_uniquement,
        niveau_maximum=niveau_maximum,
        departements=frozenset(d.strip() for d in departements.split(",") if d.strip())
        if departements
        else None,
    )
    systemes = moteur.comparer(q, contraintes, k)
    return {
        "requete": q,
        "systemes": {nom: [vars(r) for r in resultats] for nom, resultats in systemes.items()},
    }


# ── Annotation à l'aveugle (jalon J11) ───────────────────────────────────────


class Jugement(BaseModel):
    requete: str = Field(..., min_length=1)
    offre_id: int
    pertinent: bool


@app.get("/annotation", include_in_schema=False)
def page_annotation() -> FileResponse:
    return FileResponse(Path(__file__).parent / "statique" / "annotation.html")


@app.get("/annotation/lot")
def lot_a_annoter(
    q: str = Query(..., min_length=1, description="Requête à annoter"),
    profondeur: int = Query(10, ge=1, le=30, description="Résultats demandés par système"),
    moteur: MoteurRecherche = Depends(obtenir_moteur),
    depot: DepotAnnotations = Depends(obtenir_depot_annotations),
) -> dict[str, Any]:
    """Lot fusionné, dédoublonné et mélangé, sans mention du système d'origine.

    La réponse ne contient délibérément aucune provenance. La transmettre, même
    sans l'afficher, la rendrait lisible dans l'inspecteur réseau et présente
    dans les données — l'aveugle ne tiendrait plus qu'à la discipline de qui
    annote.
    """
    jugements = depot.jugements(q)
    lot = constituer_lot(moteur, q, profondeur=profondeur, jugements=jugements)
    return {
        "requete": q,
        "total": len(lot),
        "jugees": sum(1 for o in lot if o.deja_juge is not None),
        "offres": [o.en_dict() for o in lot],
    }


@app.post("/annotation", status_code=204)
def enregistrer_jugement(
    jugement: Jugement,
    depot: DepotAnnotations = Depends(obtenir_depot_annotations),
) -> None:
    try:
        depot.enregistrer(jugement.requete, jugement.offre_id, jugement.pertinent)
    except Exception as erreur:  # noqa: BLE001 — offre inexistante, base indisponible
        raise HTTPException(status_code=409, detail=str(erreur).splitlines()[0]) from erreur


@app.delete("/annotation", status_code=204)
def retirer_jugement(
    requete: str = Query(..., min_length=1),
    offre_id: int = Query(...),
    depot: DepotAnnotations = Depends(obtenir_depot_annotations),
) -> None:
    """Remet une offre en attente.

    Distinct de « non pertinent » : ne pas savoir juger n'est pas juger
    négativement, et confondre les deux transformerait l'indécision en verdict.
    """
    depot.supprimer(requete, offre_id)


@app.get("/annotation/avancement")
def avancement(
    depot: DepotAnnotations = Depends(obtenir_depot_annotations),
) -> dict[str, Any]:
    return {"total": depot.total(), "requetes": depot.requetes_annotees()}
