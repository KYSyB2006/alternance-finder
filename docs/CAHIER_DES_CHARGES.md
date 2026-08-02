# Cahier des charges — Moteur de recherche sémantique d'offres d'alternance

**Auteure** : Belva Samyra Yonta Kenne · yontabelva@gmail.com
**Version** : 1.0 — cadrage initial
**Durée cible** : 3 à 4 semaines à temps plein

---

## 1. Contexte et problème

La recherche d'offres sur les plateformes d'emploi repose sur la correspondance de mots-clés.
Une requête « data analyst » ne remonte pas une offre intitulée « analyste décisionnel »,
« chargé d'études statistiques » ou « consultant BI », alors que ces postes correspondent au même
profil. Le candidat compense en multipliant les requêtes manuelles, ce qui est chronophage et
laisse passer des offres.

Deux difficultés se superposent :

**La correspondance est lexicale, pas sémantique.** Les intitulés de poste et les descriptions
utilisent un vocabulaire hétérogène pour désigner des réalités proches.

**L'espace de recherche est vaste et le budget d'appels limité.** L'API France Travail expose plus
de 300 000 offres actives avec des quotas. Explorer exhaustivement à chaque cycle est impossible :
il faut choisir quelles requêtes lancer.

## 2. Objectifs

**Objectif principal.** Construire un système qui, à partir d'une description de profil en langage
naturel, retourne les offres d'alternance réellement pertinentes, classées, avec une justification
de leur sélection.

**Objectifs secondaires.**

1. Démontrer par la mesure que l'approche sémantique surpasse la recherche par mots-clés.
2. Concevoir un agent de collecte qui maximise les découvertes pertinentes sous contrainte de budget.
3. Produire un système à composants séparés, dont la panne d'un maillon ne fait pas tomber l'ensemble.

**Ce que le projet doit prouver sur le plan des compétences** : ingénierie de données (collecte,
déduplication, stockage), apprentissage automatique appliqué (représentations vectorielles,
classement), conception d'agent (espace d'états, politique, récompense), et rigueur d'évaluation
(protocole d'annotation, métriques, comparaison à une référence).

## 3. Périmètre

### Dans le périmètre (v1)

| # | Fonctionnalité | Justification |
|---|---|---|
| F1 | Collecte des offres via l'API France Travail, planifiée | Source de données réelle et fraîche |
| F2 | Déduplication des offres republiées | Les offres reparaissent massivement ; sans traitement, les résultats sont pollués |
| F3 | Indexation vectorielle des offres | Cœur de la recherche sémantique |
| F4 | Recherche en langage naturel avec classement | Fonctionnalité principale pour l'utilisateur |
| F5 | Agent de collecte à politique de règles | Choisit les requêtes à lancer selon le rendement observé |
| F6 | Agent de qualification avec abstention | Juge l'adéquation offre/profil et se déclare incertain quand il l'est |
| F7 | Jeu d'annotation et protocole d'évaluation | Sans mesure, aucune affirmation du projet n'est défendable |
| F8 | Interface de recherche minimale | Rendre le système démontrable |

### Hors périmètre (assumé)

**Candidature automatique.** Techniquement possible, mais envoyer des candidatures générées sans
relecture nuit à la réputation du candidat auprès des recruteurs visés. Exclu par choix, pas par
contrainte technique.

**Multi-utilisateurs, comptes, authentification.** Le système est mono-profil. L'ajouter
n'apporterait aucune compétence nouvelle et consommerait une semaine.

**Sources multiples.** Une seule API en v1. Ajouter LinkedIn ou Indeed pose des questions de
conditions d'utilisation et n'améliore pas la démonstration.

> **Décision révisée en cours de projet.** La restriction à une seule source visait
> spécifiquement LinkedIn et Indeed, dont les conditions d'utilisation interdisent l'accès
> automatisé — l'API Publisher d'Indeed a d'ailleurs fermé aux nouveaux comptes en 2022 et a été
> retirée en 2024, ce qui confirme le diagnostic a posteriori. Elle ne s'appliquait pas à toutes
> les plateformes : après examen, **La Bonne Alternance** (API de l'État, gratuite, à usage non
> lucratif — condition que ce projet remplit) et **Adzuna** (agrégateur, palier gratuit
> ~1000 appels/mois) exposent des API publiques en libre-service, sans les mêmes restrictions.
> Périmètre retenu : France Travail + La Bonne Alternance + Adzuna. Ce document conserve la
> décision d'origine — la corriger rétroactivement effacerait le fait qu'elle a changé, et
> pourquoi. Voir `db/migrations/004_source_multiple.sql` pour l'invariant qui en découle : une
> même offre republiée sur plusieurs plateformes reste dédupliquée sans rien y ajouter, la colonne
> `source` n'enregistrant que la plateforme où l'offre a été vue en premier.

**Agent à politique apprise (bandit).** Reporté après la v1 — voir §8. La politique de règles
constitue la référence contre laquelle il sera comparé.

## 4. Architecture

```
┌────────────────┐   requêtes choisies    ┌──────────────────┐
│ Agent de veille│ ─────────────────────► │ API France Travail│
│  (politique)   │ ◄───────────────────── │   (OAuth2, JSON)  │
└───────┬────────┘   offres brutes         └──────────────────┘
        │ rendement observé
        │                    ┌──────────────────────────────┐
        │                    │ Normalisation + déduplication│
        │                    └───────────────┬──────────────┘
        │                                    ▼
        │                    ┌──────────────────────────────┐
        │                    │  PostgreSQL  (offres, essais)│
        │                    └───────────────┬──────────────┘
        │                                    ▼
        │                    ┌──────────────────────────────┐
        │                    │ Encodage vectoriel + index   │
        │                    └───────────────┬──────────────┘
        │                                    ▼
        │   signal de          ┌──────────────────────────────┐
        └──── pertinence ◄──── │ Recherche + classement       │
                               └───────────────┬──────────────┘
                                               ▼
                               ┌──────────────────────────────┐
                               │ Agent de qualification (LLM) │
                               │  retenue / écartée / à revoir│
                               └───────────────┬──────────────┘
                                               ▼
                                     Interface de recherche
```

**Principe de découplage.** La recherche sémantique doit fonctionner même si l'agent de
qualification est indisponible : ce dernier enrichit les résultats, il n'en conditionne pas
l'affichage. De même, l'index reste interrogeable si la collecte est en panne.

## 5. Pile technique

| Brique | Choix | Motif |
|---|---|---|
| Langage | Python 3.11+ | Écosystème ML incontournable ; c'est la compétence à acquérir |
| Base de données | PostgreSQL 14+ | Tu maîtrises déjà SQL ; une seule base à administrer plutôt que Postgres + Qdrant |
| Vecteurs | `pgvector` si disponible, sinon tableau natif | Voir la note ci-dessous : l'extension est un optimum, pas un prérequis |
| Encodage | `sentence-transformers`, modèle multilingue | Fonctionne en local, gratuit, reproductible, pas de dépendance à une API payante |
| API web | FastAPI | Léger, documentation automatique, adapté à un service de recherche |
| Interface | Streamlit | Une interface correcte en quelques centaines de lignes ; le front n'est pas le sujet |

> **Décision révisée en cours de projet.** Streamlit a été abandonné au profit d'une page
> statique servie par FastAPI : même résultat, sans étape de construction ni vingt-trois
> dépendances transitives. Ce document conserve la décision d'origine — le corriger
> rétroactivement effacerait le fait qu'elle a changé, et pourquoi.
| Planification | `cron` ou APScheduler | Suffisant pour une collecte horaire |
| Tests | `pytest` | Nécessaire sur la déduplication et le calcul des métriques |

**Sur pgvector.** L'extension apporte un index HNSW qui rend la recherche des
plus proches voisins sous-linéaire. Elle n'est cependant pas livrée avec
PostgreSQL et, sous Windows, sa compilation réclame les outils Microsoft Visual
C++ — plusieurs gigaoctets d'outillage pour quelques centaines de kilooctets.

Le projet fonctionne donc dans les deux cas. Sans l'extension, les vecteurs sont
stockés en tableau `double precision[]` et la similarité calculée par produit
scalaire — ce qui est exact puisque les vecteurs sont normalisés. Le module
`stockage_vectoriel` détecte le mode depuis le schéma et adapte le SQL ; le
reste du code est identique, ce qu'un test vérifie en comparant les résultats
des deux modes.

Ce que le repli coûte : la comparaison devient exhaustive, sans index. Le temps
de réponse croît linéairement avec le corpus. À quelques milliers d'offres la
différence est imperceptible ; au-delà de quelques dizaines de milliers, elle se
voit. C'est pourquoi pgvector, via le conteneur Docker fourni, reste
recommandé — mais son absence ne bloque plus l'installation.

**Choix du modèle d'encodage.** Un modèle multilingue exécuté localement (famille
`paraphrase-multilingual-MiniLM` ou équivalent) plutôt qu'une API d'encodage payante : les offres
sont en français, le volume est important, et la reproductibilité compte pour l'évaluation. Le
modèle exact sera arrêté au jalon J2 après comparaison sur le jeu annoté.

## 6. Modèle de données

```sql
-- Offre normalisée, après déduplication
CREATE TABLE offre (
    id                BIGSERIAL PRIMARY KEY,
    source_id         TEXT NOT NULL,              -- identifiant France Travail
    empreinte         TEXT NOT NULL,              -- hash de déduplication
    intitule          TEXT NOT NULL,
    description       TEXT,
    entreprise        TEXT,
    code_rome         TEXT,
    type_contrat      TEXT,
    commune           TEXT,
    code_postal       TEXT,
    latitude          DOUBLE PRECISION,
    longitude         DOUBLE PRECISION,
    date_publication  TIMESTAMPTZ,
    date_collecte     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    vecteur           vector(384),                -- dimension selon le modèle retenu
    CONSTRAINT uq_offre_empreinte UNIQUE (empreinte)
);

CREATE INDEX idx_offre_vecteur ON offre USING hnsw (vecteur vector_cosine_ops);
CREATE INDEX idx_offre_rome    ON offre (code_rome);
CREATE INDEX idx_offre_date    ON offre (date_publication DESC);

-- Journal des appels de l'agent de veille : alimente la politique
CREATE TABLE essai_collecte (
    id                BIGSERIAL PRIMARY KEY,
    horodatage        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    requete           JSONB NOT NULL,             -- rome, zone, mots-cles, fraicheur
    nb_offres_recues  INT NOT NULL,
    nb_offres_neuves  INT NOT NULL,               -- après déduplication
    nb_pertinentes    INT,                        -- rempli après qualification
    cout_appels       INT NOT NULL DEFAULT 1
);

-- Jeu d'annotation : la vérité terrain de l'évaluation
CREATE TABLE annotation (
    id           BIGSERIAL PRIMARY KEY,
    requete      TEXT NOT NULL,
    offre_id     BIGINT NOT NULL REFERENCES offre(id),
    pertinent    BOOLEAN NOT NULL,
    annote_le    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_annotation UNIQUE (requete, offre_id)
);

-- Sortie de l'agent de qualification
CREATE TABLE qualification (
    offre_id     BIGINT PRIMARY KEY REFERENCES offre(id),
    verdict      TEXT NOT NULL CHECK (verdict IN ('retenue','ecartee','a_revoir')),
    justification TEXT,
    criteres     JSONB,                           -- rythme, niveau, technos, zone
    modele       TEXT NOT NULL,
    evalue_le    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

**Sur la déduplication.** L'empreinte se calcule sur un triplet normalisé — intitulé, entreprise,
commune — après passage en minuscules, suppression des accents et de la ponctuation. La contrainte
`UNIQUE` fait le travail à l'insertion : c'est la base qui garantit l'invariant, pas le code
applicatif.

## 7. Agent de veille — spécification

**Problème.** À chaque cycle, choisir un sous-ensemble de requêtes à lancer, sous budget d'appels,
pour maximiser les offres pertinentes inédites découvertes.

**État.** Pour chaque requête candidate : nombre de fois lancée, offres neuves obtenues,
offres pertinentes confirmées, horodatage du dernier lancement.

**Actions.** Une requête est un tuple `(code_rome, zone, mots_cles, fraicheur)`. L'espace est
volontairement discrétisé : une dizaine de codes ROME pertinents, quelques zones, un petit
ensemble de variantes lexicales. Objectif : quelques centaines de bras, pas des millions.

**Récompense.** `nb_offres_pertinentes / cout_appels`, la pertinence provenant de l'agent de
qualification. En l'absence de qualification, on retombe sur `nb_offres_neuves / cout_appels`.

**Politique v1 (règles).** Ordonner les requêtes par rendement historique, réserver une fraction
fixe du budget à des requêtes jamais essayées, et pénaliser celles lancées trop récemment pour
éviter de ré-interroger un segment inchangé.

**Critère de réussite.** À budget d'appels égal, découvrir davantage d'offres pertinentes qu'une
liste de requêtes fixes définie à l'avance.

## 8. Protocole d'évaluation

C'est la partie qui donne sa valeur au projet : sans elle, aucune affirmation n'est défendable.

**Constitution du jeu de test.** Rédiger 20 requêtes réalistes couvrant différentes formulations
d'un même besoin. Pour chacune, réunir les 20 premiers résultats des systèmes comparés, mélanger
et anonymiser leur provenance, puis annoter chaque couple requête/offre en pertinent ou non.
Volume cible : 200 à 400 couples annotés.

**Précaution méthodologique.** L'annotation se fait à l'aveugle sur la provenance : sans cela,
juger soi-même son propre système biaise le résultat en sa faveur. Ré-annoter 10 % des couples à
quelques jours d'intervalle donne une mesure de la stabilité du jugement.

**Systèmes comparés.**

| Nom | Description |
|---|---|
| S0 — référence | Recherche par mots-clés de l'API, sans traitement |
| S1 — sémantique | Similarité cosinus sur les vecteurs |
| S2 — hybride | S1 plus filtres symboliques durs (rythme, zone, niveau) |

**Métriques.** `precision@10` en métrique principale — sur une recherche d'emploi, ce qui compte
est la qualité de la première page. `NDCG@10` en complément pour tenir compte du rang.
`rappel@50` pour vérifier qu'on ne perd pas d'offres pertinentes.

**Pour l'agent de qualification.** Taux d'accord avec les annotations humaines, calculé
séparément sur les cas où il ne s'abstient pas, et taux d'abstention. Un agent qui s'abstient sur
30 % des cas mais atteint 95 % d'accord sur le reste vaut mieux qu'un agent jamais abstentionniste
à 78 %.

## 9. Critères d'acceptation de la v1

Le projet est considéré comme livré lorsque :

1. La collecte tourne de façon planifiée et alimente la base sans intervention manuelle.
2. La déduplication est couverte par des tests automatisés, y compris sur des cas limites.
3. Une requête en langage naturel retourne des résultats classés en moins d'une seconde.
4. Le jeu annoté compte au moins 200 couples.
5. Les trois systèmes sont comparés sur les mêmes requêtes, avec les chiffres publiés dans le dépôt.
6. L'agent de qualification produit un verdict à trois issues avec justification.
7. Le système reste interrogeable lorsque l'agent de qualification est désactivé.
8. Le README permet à un tiers de reproduire l'installation et l'évaluation.

## 10. Risques identifiés

| Risque | Probabilité | Impact | Parade |
|---|---|---|---|
| Quotas d'API plus restrictifs que prévu | moyenne | fort | Cacher les réponses brutes sur disque dès le jalon 1 ; l'évaluation rejoue le cache sans consommer d'appels |
| Volume d'offres d'alternance data insuffisant en région | moyenne | moyen | Élargir aux stages et aux CDI juniors pour constituer le corpus, filtrer à l'affichage |
| L'annotation prend plus de temps que prévu | forte | moyen | Annoter par lots de 50, commencer dès le jalon 2, viser 200 couples et non 400 |
| L'écart sémantique/mots-clés est faible | faible | fort | C'est un résultat en soi : le publier avec l'analyse des cas où chaque approche gagne |
| Dérive vers un agent conversationnel | moyenne | fort | Le périmètre l'exclut explicitement ; la métrique reste `precision@10` |

## 11. Livrables

- Code source dans un dépôt public, avec README reproductible
- Schéma SQL et migrations versionnées
- Jeu d'annotation exporté en CSV, versionné avec le code
- Rapport d'évaluation : tableau comparatif des trois systèmes, analyse des cas d'échec
- Interface de démonstration exécutable en local
- Page portfolio structurée selon la méthode CAR, avec captures
