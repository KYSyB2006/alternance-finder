# Moteur de recherche sémantique d'offres d'alternance

Recherche d'offres en langage naturel, collecte pilotée par un agent adaptatif, et évaluation
chiffrée face à une référence par mots-clés.

**Belva Samyra Yonta Kenne** — yontabelva@gmail.com

> **État : cadrage terminé, développement non commencé.**
> Voir [`docs/CAHIER_DES_CHARGES.md`](docs/CAHIER_DES_CHARGES.md) et
> [`docs/PLANNING.md`](docs/PLANNING.md).

---

## Le problème

La recherche par mots-clés d'une plateforme d'emploi rate les offres dont l'intitulé diffère de la
requête. « Data analyst » ne remonte pas « analyste décisionnel » ni « chargé d'études
statistiques », alors qu'il s'agit du même profil. Par ailleurs, l'API expose plus de 300 000
offres avec des quotas : il faut choisir quelles requêtes lancer plutôt que tout explorer.

## L'approche

Encodage sémantique des offres et des requêtes dans un espace vectoriel commun, filtres
symboliques durs par-dessus (rythme d'alternance, zone, niveau), et un agent qui apprend quelles
requêtes de collecte rapportent le plus par appel consommé.

Trois systèmes sont comparés sur un jeu annoté à la main :

| Système | Description |
|---|---|
| S0 | Recherche par mots-clés de l'API — la référence à battre |
| S1 | Similarité sémantique seule |
| S2 | Sémantique plus filtres symboliques |

Les résultats seront publiés dans `docs/EVALUATION.md`, y compris s'ils sont défavorables à
l'approche sémantique.

## Pile technique

Python 3.11 · PostgreSQL 16 + pgvector · sentence-transformers · FastAPI · Streamlit

## Installation

```bash
python -m venv .venv && source .venv/bin/activate   # Windows : .venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env      # renseigner les identifiants France Travail
createdb alternance
psql -d alternance -f db/migrations/001_schema_initial.sql
```

Les identifiants s'obtiennent gratuitement sur [francetravail.io](https://francetravail.io) :
créer une application, activer l'API « Offres d'emploi v2 ».

## Structure

```
src/collecte/     client API, normalisation, déduplication
src/indexation/   encodage vectoriel, gestion de l'index
src/recherche/    recherche sémantique, filtres, classement
src/agents/       agent de veille (politique), agent de qualification
db/migrations/    schéma versionné
data/cache/       réponses API brutes — permet de rejouer sans consommer de quota
data/annotations/ jeu annoté, versionné avec le code
tests/            pytest, en priorité sur la déduplication et les métriques
docs/             cahier des charges, planning, rapport d'évaluation
```

## Périmètre exclu, et pourquoi

**Candidature automatique.** Techniquement faisable, mais envoyer des candidatures générées sans
relecture dessert le candidat auprès des recruteurs visés.

**Assistant conversationnel.** Le sujet est la qualité du classement et sa mesure, pas une couche
de dialogue. Les projets de ce type sont trop nombreux pour être distinctifs.

**Sources multiples.** Une seule API en v1 : ajouter LinkedIn ou Indeed soulève des questions de
conditions d'utilisation sans rien apporter à la démonstration.
