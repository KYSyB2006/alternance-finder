# Planning de développement — 4 semaines intensives

**Hypothèse de charge** : temps plein, ~6 h productives par jour, 5 jours par semaine.
**Principe directeur** : chaque semaine se termine par quelque chose de démontrable. Si une
semaine dérape, on coupe dans le périmètre de la suivante — jamais dans l'évaluation, qui est
ce qui donne sa valeur au projet.

---

## Vue d'ensemble

| Semaine | Thème | Livrable démontrable en fin de semaine |
|---|---|---|
| 1 | Données | La base se remplit toute seule, sans doublons |
| 2 | Recherche sémantique | Une requête en français retourne des offres classées |
| 3 | Évaluation et agents | Des chiffres qui comparent trois systèmes |
| 4 | Finition et restitution | Démo, rapport, portfolio |

**Point de bascule au jour 12.** Si la recherche sémantique n'est pas fonctionnelle à ce
moment-là, abandonner l'agent de qualification (F6) et concentrer le reste du temps sur
l'évaluation de S0 contre S1. Un projet mesuré avec deux systèmes vaut mieux qu'un projet riche
sans chiffres.

---

## Semaine 1 — Socle de données

L'objectif est d'avoir une base qui se remplit seule. Rien de ce qui suit n'a de sens sans un
corpus propre.

### Jour 1 — Accès et cadrage technique

- Créer le compte sur `francetravail.io`, déclarer l'application, activer l'API Offres d'emploi v2
- Obtenir un jeton OAuth2, réussir un premier appel authentifié
- Explorer la structure de réponse : champs disponibles, valeurs de `code_rome`, filtres possibles
- Initialiser le dépôt : arborescence, `.gitignore`, `requirements.txt`, README squelette

> **Attention** : consigner immédiatement les quotas observés. Toute la stratégie de l'agent en
> dépend, et découvrir une limite au jour 15 coûterait cher.

### Jour 2 — Collecte brute et cache

- Client d'API avec gestion du renouvellement de jeton et des erreurs 429
- **Cache disque des réponses brutes en JSON**, horodatées
- Premier corpus : 2 000 à 5 000 offres sur les codes ROME pertinents

> Le cache est la décision la plus rentable de la semaine : il permet de rejouer toute la chaîne
> de traitement et l'évaluation sans reconsommer d'appels API.

### Jour 3 — Base et normalisation

- PostgreSQL 16 + extension `pgvector` installés
- Schéma `offre` créé via un fichier de migration versionné
- Normalisation : minuscules, suppression des accents et de la ponctuation, nettoyage HTML
- Insertion du corpus depuis le cache

### Jour 4 — Déduplication

- Calcul de l'empreinte sur intitulé + entreprise + commune normalisés
- Contrainte `UNIQUE` posée en base, insertion en `ON CONFLICT DO NOTHING`
- **Tests `pytest`** sur les cas limites : même offre republiée, accents différents, casse
  différente, entreprise absente
- Mesurer et consigner le taux de doublons réel du corpus

> C'est ton terrain, tu l'as déjà fait sur MediConnect. Fais-le proprement : ce sera un cas
> d'étude du portfolio.

### Jour 5 — Planification et bilan

- Collecte planifiée toutes les heures (cron ou APScheduler)
- Journalisation dans `essai_collecte` : requête, offres reçues, offres neuves, coût
- Laisser tourner le week-end pour accumuler du corpus

**Fin de semaine 1 — vérifier que** : la base contient plusieurs milliers d'offres, le taux de
doublons est chiffré, la collecte tourne sans intervention, les tests passent.

---

## Semaine 2 — Recherche sémantique

### Jour 6 — Encodage

- Installer `sentence-transformers`, charger un modèle multilingue
- Définir le texte à encoder : intitulé + description tronquée, en documentant le choix
- Encoder le corpus par lots, stocker dans la colonne `vecteur`
- Chronométrer : temps d'encodage par offre, taille du modèle

### Jour 7 — Index et recherche

- Index HNSW sur la colonne vectorielle
- Fonction de recherche : encoder la requête, similarité cosinus, top-k
- Vérifier le temps de réponse (< 1 s exigé)

### Jour 8 — Comparaison de modèles

- Comparer deux ou trois modèles d'encodage sur une dizaine de requêtes, jugement qualitatif
- **Arrêter le choix définitivement** et le consigner avec sa justification
- Ré-encoder le corpus avec le modèle retenu si nécessaire

> Ne pas y passer plus d'une journée. Le gain marginal entre deux bons modèles multilingues est
> faible comparé au temps qu'il reste à investir dans l'évaluation.

### Jour 9 — Filtres symboliques (S2)

- Extraire par règles : rythme d'alternance, niveau requis, zone géographique
- Appliquer en filtre dur avant le classement sémantique
- C'est le volet hybride règles + statistique, celui qui prolonge ton profil Teeko

### Jour 10 — API et interface

- FastAPI : endpoint `/recherche` prenant une requête en français
- Streamlit : champ de saisie, liste de résultats, score affiché
- Premier essai de bout en bout sur tes propres besoins réels

**Fin de semaine 2 — vérifier que** : une requête en français retourne des résultats classés en
moins d'une seconde, les trois systèmes S0, S1 et S2 sont interrogeables.

**Point de bascule (jour 12 au plus tard)** : si ce n'est pas atteint, couper F6.

---

## Semaine 3 — Évaluation et agents

C'est la semaine qui fait la différence entre un projet d'étudiant et un projet défendable.

### Jour 11 — Constitution du jeu d'annotation

- Rédiger 20 requêtes réalistes, formulations variées pour des besoins proches
- Pour chaque requête, collecter le top 20 de S0, S1 et S2
- Fusionner, dédupliquer, **mélanger et masquer la provenance**
- Construire une interface d'annotation minimale (Streamlit suffit)

### Jour 12 — Annotation, premier lot

- Annoter 100 à 150 couples
- Consigner les cas douteux : ils nourriront l'analyse d'erreurs

> À faire par sessions courtes. L'annotation en continu fatigue et dégrade la cohérence du
> jugement, ce qui pollue la vérité terrain.

### Jour 13 — Métriques et premiers résultats

- Implémenter `precision@10`, `NDCG@10`, `rappel@50`, avec tests unitaires sur des cas connus
- Produire le tableau comparatif S0 / S1 / S2
- **Analyser les échecs** : sur quelles requêtes la sémantique perd-elle, et pourquoi ?

### Jour 14 — Agent de veille

- Espace de requêtes discrétisé : codes ROME × zones × variantes lexicales
- Politique de règles : rendement historique, quota d'exploration, pénalité de récence
- Comparer à une liste fixe, sur un budget d'appels identique, en rejouant le cache

### Jour 15 — Agent de qualification

- Prompt structuré : offre + profil en entrée, verdict à trois issues + justification + critères
- **Abstention obligatoire** quand l'information manque
- Mesurer le taux d'accord avec tes annotations et le taux d'abstention
- Compléter l'annotation jusqu'à 200 couples si le temps le permet

**Fin de semaine 3 — vérifier que** : le tableau comparatif existe avec de vrais chiffres,
l'agent de veille est comparé à une référence, l'agent de qualification a un taux d'accord mesuré.

---

## Semaine 4 — Finition et restitution

### Jour 16 — Robustesse

- Vérifier le découplage : désactiver l'agent de qualification, la recherche doit fonctionner
- Gestion des pannes : API indisponible, base inaccessible, modèle non chargé
- Reprendre la couverture de tests sur les parties critiques

### Jour 17 — Rapport d'évaluation

- Rédiger `docs/EVALUATION.md` : protocole, tableaux, analyse des erreurs, limites
- Générer les graphiques comparatifs
- Énoncer explicitement ce qui n'a pas été mesuré

### Jour 18 — Documentation et reproductibilité

- README permettant à un tiers d'installer et de relancer l'évaluation
- Export du jeu d'annotation en CSV, versionné
- Nettoyage du dépôt, cohérence des noms, suppression du code mort

### Jour 19 — Démonstration

- Captures d'écran de l'interface
- Enregistrement d'une démonstration de deux minutes
- Vérifier l'installation depuis zéro sur une machine propre

### Jour 20 — Portfolio

- Page portfolio selon la méthode CAR — la skill `portfolio-github` s'en charge
- Cas 1 : l'agent de veille sous contrainte de budget
- Cas 2 : l'évaluation comparée des trois systèmes
- Publication sur GitHub Pages

---

## Ce qu'il faut protéger

Si le temps manque, ces trois éléments passent avant tout le reste, parce que ce sont eux qui
rendent le projet défendable en entretien :

1. **Le jeu annoté et les métriques.** Sans chiffres, le projet retombe dans le travers de tes
   deux précédents portfolios.
2. **La déduplication testée.** C'est ta signature technique, et elle se démontre en trente secondes.
3. **Le README reproductible.** Un projet qu'un recruteur ne peut pas lancer est un projet qu'il
   ne vérifiera pas.

À l'inverse, ces éléments sont sacrifiables sans dommage : la beauté de l'interface, le nombre de
modèles d'encodage comparés, le volume du corpus au-delà de quelques milliers d'offres, et
l'agent à politique apprise — qui reste une extension naturelle une fois la référence établie.

---

## Après la v1

Le bandit (UCB ou échantillonnage de Thompson) prend tout son sens une fois la politique de règles
mesurée : tu disposes alors d'une référence à battre et d'un protocole pour le prouver. C'est
l'extension la plus rentable, et elle transforme le projet en démonstration d'apprentissage par
renforcement appliqué — sur un problème réel, pas sur un environnement de simulation.
