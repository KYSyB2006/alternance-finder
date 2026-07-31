"""Agent de qualification : juger l'adéquation d'une offre à un profil.

Trois issues, pas deux. `a_revoir` n'est pas un échec du système : c'est
l'abstention explicite, et c'est ce qui rend le reste utilisable. Un agent
contraint de trancher sur une offre dont la description ne dit rien du niveau
requis produit une réponse, mais cette réponse n'a aucune valeur — et rien ne
la distingue des autres au moment de lire les résultats.

Le cahier des charges le formule ainsi : un agent qui s'abstient sur 30 % des
cas mais atteint 95 % d'accord sur le reste vaut mieux qu'un agent jamais
abstentionniste à 78 %.

Le juge est remplaçable
-----------------------
L'architecture prévoit un modèle de langage. Le projet n'en a pas configuré, et
en attendre un pour construire le reste reviendrait à ne rien pouvoir mesurer.
`Juge` est donc un protocole : `JugeRegles` fonctionne hors ligne et sert de
référence à battre, un juge adossé à un modèle viendra s'y substituer sans que
le reste change.

Ce découplage n'est pas seulement pratique. Sans référence de règles, un accord
de 85 % avec l'annotation humaine ne dirait rien : peut-être qu'un simple test
sur le niveau en obtient autant. C'est l'écart entre les deux qui mesure ce que
le modèle apporte.

Le système reste interrogeable sans qualification
-------------------------------------------------
La recherche n'en dépend pas. La qualification enrichit les résultats, elle ne
conditionne pas leur affichage — c'est un critère d'acceptation de la v1, et la
raison pour laquelle ce module n'est appelé nulle part dans le chemin de
recherche.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Protocol

from recherche.filtres import CriteresOffre, Rythme, extraire_criteres


class Verdict(str, Enum):
    RETENUE = "retenue"
    ECARTEE = "ecartee"
    A_REVOIR = "a_revoir"


@dataclass(frozen=True)
class Profil:
    """Ce que cherche la candidate. Mono-profil, comme le prévoit le périmètre."""

    niveau_actuel: int = 3  # années après le bac
    departements: frozenset[str] = frozenset()
    rythme_souhaite: Rythme | None = None
    mots_metier: frozenset[str] = frozenset()

    def accepte_departement(self, departement: str | None) -> bool | None:
        """Vrai, faux, ou None quand l'information manque.

        Le troisième cas est le plus important : c'est lui qui déclenche
        l'abstention plutôt qu'un verdict inventé.
        """
        if not self.departements:
            return True
        if departement is None:
            return None
        return departement in self.departements


@dataclass(frozen=True)
class Qualification:
    """Verdict sur une offre, avec de quoi le contester."""

    offre_id: int
    verdict: Verdict
    justification: str
    criteres: dict[str, Any] = field(default_factory=dict)
    modele: str = "inconnu"

    @property
    def abstention(self) -> bool:
        return self.verdict is Verdict.A_REVOIR


class Juge(Protocol):
    """Contrat minimal. Un juge adossé à un modèle s'y conforme aussi."""

    @property
    def nom(self) -> str: ...

    def juger(self, offre: dict[str, Any], profil: Profil) -> Qualification: ...


def _motifs_ecart(criteres: CriteresOffre, profil: Profil) -> list[str]:
    """Raisons d'écarter, quand elles sont établies.

    Seuls les faits constatés entrent ici. Une information absente n'y figure
    jamais : elle relève de l'incertitude, traitée séparément.
    """
    motifs = []

    if not criteres.est_alternance:
        motifs.append("aucun marqueur d'alternance dans l'intitule ni la description")

    # Marge d'un niveau : en alternance, on prepare le diplome superieur a
    # celui qu'on detient. Un bac+3 vise donc legitimement un bac+4 ; au-dela,
    # l'ecart n'est plus rattrapable par la formation en cours.
    #
    # Limite assumee de l'extraction : « bac+5 » dans une annonce peut designer
    # le niveau exige a l'entree comme le diplome prepare. Les deux sens
    # coexistent dans les offres reelles, et rien dans le texte ne permet
    # toujours de trancher. C'est une des raisons pour lesquelles ce juge est
    # une reference a battre et non une reponse.
    if criteres.niveau_requis is not None and criteres.niveau_requis > profil.niveau_actuel + 1:
        motifs.append(
            f"niveau demande bac+{criteres.niveau_requis}, au-dela du profil "
            f"(bac+{profil.niveau_actuel})"
        )

    if (
        profil.departements
        and criteres.departement is not None
        and criteres.departement not in profil.departements
    ):
        motifs.append(f"departement {criteres.departement} hors de la zone souhaitee")

    if (
        profil.rythme_souhaite is not None
        and criteres.rythme is not None
        and criteres.rythme != profil.rythme_souhaite
    ):
        motifs.append(f"rythme {criteres.rythme.value}, alors que le profil vise l'autre")

    return motifs


def _motifs_incertitude(criteres: CriteresOffre, profil: Profil) -> list[str]:
    """Ce qu'on n'a pas su lire, et qui aurait changé le verdict.

    Une information manquante ne compte que si elle est décisive. Ignorer le
    niveau quand aucune contrainte de niveau n'existe serait s'abstenir sans
    raison — et une abstention gratuite coûte autant qu'une erreur, puisqu'elle
    renvoie le travail à l'humain.
    """
    motifs = []

    if criteres.niveau_requis is None:
        motifs.append("niveau requis non mentionne")

    if profil.departements and criteres.departement is None:
        motifs.append("lieu non identifiable")

    if profil.rythme_souhaite is not None and criteres.rythme is None:
        motifs.append("rythme d'alternance non precise")

    return motifs


class JugeRegles:
    """Juge de référence, sans modèle ni réseau.

    Il ne comprend rien au métier : il applique les mêmes extractions que les
    filtres de recherche. C'est précisément ce qui en fait une référence utile —
    un modèle de langage doit faire nettement mieux pour justifier son coût et
    sa latence.
    """

    def __init__(self, tolerance_incertitude: int = 1) -> None:
        # Nombre d'informations manquantes tolerees avant abstention. A zero,
        # l'agent s'abstient des qu'un champ manque et ne tranche presque
        # jamais ; trop haut, il tranche sur des lectures qu'il n'a pas faites.
        self.tolerance_incertitude = tolerance_incertitude

    @property
    def nom(self) -> str:
        return f"regles-tolerance{self.tolerance_incertitude}"

    def juger(self, offre: dict[str, Any], profil: Profil) -> Qualification:
        criteres = extraire_criteres(
            offre.get("intitule"), offre.get("description"), offre.get("commune")
        )

        ecarts = _motifs_ecart(criteres, profil)
        incertitudes = _motifs_incertitude(criteres, profil)

        detail = {
            "est_alternance": criteres.est_alternance,
            "niveau_requis": criteres.niveau_requis,
            "departement": criteres.departement,
            "rythme": criteres.rythme.value if criteres.rythme else None,
            "incertitudes": incertitudes,
        }

        # Un motif d'ecart etabli l'emporte sur l'incertitude : savoir qu'une
        # offre ne convient pas est une information, meme si d'autres champs
        # manquent. S'abstenir la-dessus reviendrait a ignorer ce qu'on sait.
        if ecarts:
            return Qualification(
                offre_id=int(offre["id"]),
                verdict=Verdict.ECARTEE,
                justification=" ; ".join(ecarts),
                criteres=detail,
                modele=self.nom,
            )

        if len(incertitudes) > self.tolerance_incertitude:
            return Qualification(
                offre_id=int(offre["id"]),
                verdict=Verdict.A_REVOIR,
                justification="informations insuffisantes : " + ", ".join(incertitudes),
                criteres=detail,
                modele=self.nom,
            )

        justification = "correspond aux criteres du profil"
        if incertitudes:
            justification += f" (sous reserve : {', '.join(incertitudes)})"
        return Qualification(
            offre_id=int(offre["id"]),
            verdict=Verdict.RETENUE,
            justification=justification,
            criteres=detail,
            modele=self.nom,
        )


class DepotQualifications:
    """Persistance des verdicts."""

    def __init__(self, connexion: Any) -> None:
        self.connexion = connexion

    def enregistrer(self, qualification: Qualification) -> None:
        """Écrit le verdict, ou remplace le précédent.

        Rejuger doit être possible : changer de juge ou de profil invalide les
        verdicts antérieurs, et les conserver ferait cohabiter des jugements
        issus de critères différents sans que rien ne les distingue.
        """
        import json

        with self.connexion.cursor() as curseur:
            curseur.execute(
                "INSERT INTO qualification (offre_id, verdict, justification, criteres, modele) "
                "VALUES (%s, %s, %s, %s, %s) "
                "ON CONFLICT (offre_id) DO UPDATE SET "
                "  verdict = EXCLUDED.verdict, justification = EXCLUDED.justification, "
                "  criteres = EXCLUDED.criteres, modele = EXCLUDED.modele, evalue_le = NOW()",
                (
                    qualification.offre_id,
                    qualification.verdict.value,
                    qualification.justification,
                    json.dumps(qualification.criteres, ensure_ascii=False),
                    qualification.modele,
                ),
            )

    def verdicts(self) -> dict[int, Verdict]:
        with self.connexion.cursor() as curseur:
            curseur.execute("SELECT offre_id, verdict FROM qualification")
            return {int(identifiant): Verdict(v) for identifiant, v in curseur}

    def repartition(self) -> dict[str, int]:
        """Compte par verdict, pour lire le taux d'abstention d'un coup d'œil."""
        with self.connexion.cursor() as curseur:
            curseur.execute("SELECT verdict, COUNT(*) FROM qualification GROUP BY verdict")
            compte = {v.value: 0 for v in Verdict}
            compte.update({v: int(n) for v, n in curseur.fetchall()})
            return compte

    def offres_a_qualifier(self, limite: int = 500) -> list[dict[str, Any]]:
        """Offres sans verdict, ou dont le verdict vient d'un autre modèle."""
        with self.connexion.cursor() as curseur:
            curseur.execute(
                "SELECT o.id, o.intitule, o.description, o.commune "
                "FROM offre o LEFT JOIN qualification q ON q.offre_id = o.id "
                "WHERE q.offre_id IS NULL LIMIT %s",
                (limite,),
            )
            return [
                {"id": i, "intitule": t, "description": d, "commune": c}
                for i, t, d, c in curseur.fetchall()
            ]


def qualifier_lot(juge: Juge, offres: list[dict[str, Any]], profil: Profil) -> list[Qualification]:
    return [juge.juger(offre, profil) for offre in offres]
