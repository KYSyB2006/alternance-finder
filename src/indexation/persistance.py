"""Conservation sur disque de l'encodeur ajusté.

Pourquoi ce module existe
-------------------------
`EncodeurTfidf` doit être ajusté sur le corpus : son vocabulaire, et surtout la
base produite par la SVD tronquée, dépendent des textes vus. Deux ajustements
sur des corpus différents ne définissent donc **pas le même espace vectoriel** —
jusqu'au signe des axes, que la SVD ne fixe pas.

Tant que le corpus ne bougeait pas, cela ne se voyait pas : `indexer.py` et
`servir.py` réajustaient chacun de leur côté sur les mêmes textes et, à
`random_state` fixé, retombaient sur la même base. Dès que la veille ajoute des
offres, ce n'est plus vrai. Mesuré sur le corpus de démonstration : après un
élargissement de 9 %, la même offre réencodée donne un cosinus de **−0,14** avec
son vecteur de la veille, et le premier écran de résultats d'une requête change
entièrement. Rien ne remonte en erreur — les scores restent plausibles, ils sont
seulement faux.

D'où ce module : l'encodeur est ajusté **une fois**, conservé, et rechargé
ensuite. Le réajuster redevient une action explicite (`--reajuster`), qui oblige
à réencoder tout le corpus puisqu'elle invalide les vecteurs existants.

Sur la compatibilité
--------------------
Un objet sérialisé par `joblib` n'est relisable que par des versions
compatibles des bibliothèques qui le composent. Recharger un encodeur produit
par une autre version de scikit-learn peut échouer bruyamment — ou pire,
réussir en silence avec un comportement modifié. Une signature est donc écrite
à côté de l'objet et vérifiée au chargement : en cas d'écart, `charger` renvoie
None, et l'appelant réajuste proprement plutôt que d'utiliser un objet douteux.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# Sous `data/`, à côté du cache de collecte : c'est un artefact reconstructible,
# pas une donnée du projet. Ignoré par git pour cette raison.
CHEMIN_DEFAUT = Path("data") / "encodeur.joblib"


# Au-delà de ce facteur d'écart entre le corpus d'ajustement et le corpus
# actuel, le vocabulaire de l'encodeur ne représente plus vraiment ce qu'il
# indexe. On le signale sans réajuster d'autorité : un réajustement invalide
# tous les vecteurs stockés, ce n'est pas une décision à prendre en silence.
FACTEUR_DERIVE = 2.0


def _signature(
    encodeur: Any, base: str | None = None, ajuste_sur: int | None = None
) -> dict[str, str]:
    """Ce qui doit correspondre pour qu'un rechargement soit sûr."""
    try:
        import sklearn

        version_sklearn = sklearn.__version__
    except ImportError:  # pragma: no cover - sklearn absent = pas d'encodeur ajustable
        version_sklearn = "absent"

    signature = {
        "classe": type(encodeur).__name__,
        "nom": str(getattr(encodeur, "nom", "")),
        "dimension": str(getattr(encodeur, "dimension", "")),
        "sklearn": version_sklearn,
        "python": f"{sys.version_info.major}.{sys.version_info.minor}",
    }
    # Un encodeur TF-IDF n'a de sens que rapporté au corpus qui l'a produit.
    # Sans ces deux clés, passer du corpus de démonstration — des offres
    # fictives — à un vrai corpus France Travail rechargeait le vocabulaire des
    # offres fictives sans que rien ne le dise.
    if base is not None:
        signature["base"] = str(base)
    if ajuste_sur is not None:
        signature["ajuste_sur"] = str(ajuste_sur)
    return signature


def enregistrer(
    encodeur: Any,
    chemin: Path | str = CHEMIN_DEFAUT,
    base: str | None = None,
    ajuste_sur: int | None = None,
) -> Path:
    """Écrit l'encodeur ajusté et sa signature.

    `base` et `ajuste_sur` rattachent l'encodeur à ce sur quoi il a été ajusté :
    le nom de la base et le nombre de textes vus. Sans eux, le fichier flotte,
    et rien n'empêche de le recharger devant un corpus qui n'a plus rien à voir.

    Écriture en deux temps — fichier temporaire puis remplacement atomique —
    pour qu'un arrêt au mauvais moment ne laisse pas un encodeur tronqué que le
    prochain démarrage rechargerait comme s'il était valide.
    """
    import joblib

    chemin = Path(chemin)
    chemin.parent.mkdir(parents=True, exist_ok=True)

    provisoire = chemin.with_suffix(chemin.suffix + ".partiel")
    joblib.dump(
        {"signature": _signature(encodeur, base=base, ajuste_sur=ajuste_sur), "encodeur": encodeur},
        provisoire,
    )
    provisoire.replace(chemin)

    logger.info("encodeur conserve dans %s", chemin)
    return chemin


def charger(
    chemin: Path | str = CHEMIN_DEFAUT,
    attendu: Any | None = None,
    base: str | None = None,
    taille_corpus: int | None = None,
) -> Any | None:
    """Recharge l'encodeur, ou None s'il est absent, illisible ou incompatible.

    Renvoyer None plutôt que lever : l'appelant a toujours un chemin de repli
    valable — réajuster — et une exception ici transformerait un artefact
    périmé en panne de démarrage du service.

    `attendu` permet de vérifier en plus que l'encodeur conservé correspond à
    celui qu'on s'apprêtait à construire (même classe, même dimension).
    """
    chemin = Path(chemin)
    if not chemin.exists():
        return None

    try:
        import joblib

        contenu = joblib.load(chemin)
        encodeur = contenu["encodeur"]
        signature = contenu["signature"]
    except Exception as erreur:  # noqa: BLE001 — fichier tronque, version incompatible, etc.
        logger.warning("encodeur conserve illisible (%s) : reajustement", erreur)
        return None

    courante = _signature(encodeur)
    ecarts = [
        cle for cle in ("classe", "dimension", "sklearn") if signature.get(cle) != courante[cle]
    ]
    if ecarts:
        logger.warning(
            "encodeur conserve incompatible (%s) : reajustement",
            ", ".join(f"{cle} {signature.get(cle)!r} != {courante[cle]!r}" for cle in ecarts),
        )
        return None

    if attendu is not None:
        vise = _signature(attendu)
        if (signature.get("classe"), signature.get("dimension")) != (
            vise["classe"],
            vise["dimension"],
        ):
            logger.warning("encodeur conserve different de celui demande : reajustement")
            return None

    if not getattr(encodeur, "ajuste", True):
        logger.warning("encodeur conserve non ajuste : reajustement")
        return None

    # Changer de base, c'est changer de corpus. Le cas concret : passer du
    # corpus de demonstration — des offres fictives — aux vraies offres
    # collectees. Recharger le vocabulaire des offres fictives pour encoder les
    # vraies ne leverait aucune erreur, et degraderait tout en silence.
    if base is not None and signature.get("base") not in (None, str(base)):
        logger.warning(
            "encodeur ajuste sur la base %r, base courante %r : reajustement",
            signature.get("base"),
            str(base),
        )
        return None

    _alerter_si_derive(signature, taille_corpus)
    return encodeur


def _alerter_si_derive(signature: dict[str, str], taille_corpus: int | None) -> None:
    """Signale un corpus devenu très différent de celui de l'ajustement.

    Signale, et n'agit pas : réajuster d'autorité invaliderait tous les
    vecteurs déjà stockés, ce qui est exactement le défaut que la conservation
    de l'encodeur corrige. Le choix reste à qui lance la commande.
    """
    try:
        ajuste_sur = int(signature.get("ajuste_sur", ""))
    except (TypeError, ValueError):
        # Fichier écrit avant que cette information existe. Se taire ici a
        # laissé servir pendant des mois un encodeur ajusté sur 231 offres
        # devant un corpus de 2 362.
        if taille_corpus:
            logger.warning(
                "encodeur sans taille d'ajustement connue : impossible de savoir s'il "
                "represente encore le corpus. Reajuster une fois : "
                "python scripts/indexer.py --reajuster"
            )
        return

    if not taille_corpus or not ajuste_sur:
        return

    facteur = max(taille_corpus, ajuste_sur) / min(taille_corpus, ajuste_sur)
    if facteur >= FACTEUR_DERIVE:
        logger.warning(
            "encodeur ajuste sur %d textes, corpus actuel de %d : son vocabulaire "
            "ne represente plus le corpus. Reajuster quand ce sera opportun : "
            "python scripts/indexer.py --reajuster",
            ajuste_sur,
            taille_corpus,
        )
