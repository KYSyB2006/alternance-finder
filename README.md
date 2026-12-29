# Moteur de recherche sémantique d'offres d'alternance

Recherche d'offres en langage naturel, collecte pilotée par un agent adaptatif, et évaluation
chiffrée face à une référence par mots-clés.

**Belva Samyra Yonta Kenne** — yontabelva@gmail.com

[![Tests](https://github.com/KYSyB2006/alternance-finder/actions/workflows/tests.yml/badge.svg)](https://github.com/KYSyB2006/alternance-finder/actions/workflows/tests.yml)
[![Couverture](https://img.shields.io/badge/couverture-min.%2095%25-brightgreen)](https://github.com/KYSyB2006/alternance-finder/blob/main/.github/workflows/tests.yml)

> **État : v1 fonctionnellement complète**, 4 critères d'acceptation sur 8 pleinement atteints.
> Voir l'audit honnête dans [`docs/ACCEPTATION.md`](docs/ACCEPTATION.md), qui dit aussi ce qui
> manque : l'ordonnancement de la collecte, et les 200 couples annotés.
> Voir [`docs/CAHIER_DES_CHARGES.md`](docs/CAHIER_DES_CHARGES.md) et
> [`docs/PLANNING.md`](docs/PLANNING.md).

<p align="center">
  <img src="docs/images/recherche_comparaison_clair.jpg" width="49%" alt="Comparaison des trois systèmes, thème clair">
  <img src="docs/images/recherche_comparaison_sombre.jpg" width="49%" alt="Comparaison des trois systèmes, thème sombre">
</p>
<p align="center">
  <img src="docs/images/recherche_comparee.gif" width="70%" alt="Recherche comparée en action">
</p>
<p align="center">
  <img src="docs/images/annotation.jpg" width="70%" alt="Annotation à l'aveugle">
</p>

> Captures prises sur le corpus de démonstration (`python scripts/demo.py`) : les entreprises et
> offres qui y apparaissent (« Kappa Groupe », « Xi Analytics »...) sont fictives.

## Fonctionnalités

- **Recherche sémantique en langage naturel**, comparée en direct à une recherche par mots-clés
  (systèmes S0/S1/S2 — voir « L'approche » ci-dessous)
- **Collecte multi-source** : France Travail, La Bonne Alternance et Adzuna, avec déduplication
  automatique des offres republiées sur plusieurs plateformes
- **Candidature directe** : bouton « Postuler » sur les offres qui portent une URL de candidature
  fournie par la source (`Offre.url`)
- **Annotation à l'aveugle** intégrée à l'interface, pour construire le jeu de référence sans que
  le juge sache quel système a proposé quelle offre
- **Deux agents** : veille adaptative pour choisir quelles requêtes de collecte lancer, et
  qualification (`retenue` / `écartée` / `à revoir`) pour filtrer les résultats
- **Questions en langage naturel (RAG)** : un modèle de langage local répond à partir des offres
  retrouvées et cite ses sources, en ligne de commande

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
l'approche sémantique. Ce fichier est **volontairement absent du dépôt** tant que l'annotation
n'est pas faite : un rapport produit à partir de jugements de mise au point aurait toutes les
apparences d'une mesure sans en être une.

## Pile technique

Python 3.11 – 3.13 · PostgreSQL 16 + pgvector · scikit-learn ou sentence-transformers ·
FastAPI

L'interface est une page statique servie par le même processus que l'API. Le cahier des charges
prévoyait Streamlit ; l'abandonner supprime une étape de construction et une dépendance de
vingt-trois paquets, pour un résultat plus rapide à charger. Le front n'étant pas le sujet du
projet, la solution la plus simple qui tienne était la bonne.

> **Version de Python.** Rester en 3.11, 3.12 ou 3.13. L'écosystème scientifique — numpy,
> scikit-learn, PyTorch — publie ses binaires précompilés avec plusieurs mois de retard sur
> chaque nouvelle version de Python. Sur 3.14, pip tente de compiler depuis les sources et
> réclame une chaîne C complète, ce qui échoue dans la quasi-totalité des cas.
>
> Vérifier avec `python --version`. Si besoin, créer l'environnement avec une version
> précise : `py -3.12 -m venv .venv` sous Windows, `python3.12 -m venv .venv` ailleurs.

## Installation

Les dépendances sont séparées par usage, pour qu'un échec sur un composant optionnel
n'empêche pas le reste de fonctionner.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows : .venv\Scripts\activate

pip install -r requirements.txt        # noyau : collecte, base, recherche
pip install -r requirements-dev.txt    # tests
pip install -r requirements-local.txt  # base jetable, sans Docker (facultatif)
pip install -r requirements-ml.txt     # encodage vectoriel
pip install -r requirements-api.txt    # service HTTP et interface (facultatif)
```

### Base de données

Le projet a besoin de PostgreSQL **avec l'extension pgvector**. Celle-ci n'est pas livrée
avec PostgreSQL, et sa compilation sous Windows réclame les outils Microsoft Visual C++ —
environ 2 Go d'outillage pour quelques centaines de kilooctets d'extension.

Le conteneur fourni l'embarque déjà :

```bash
docker compose up -d          # démarre PostgreSQL 16 + pgvector sur le port 5433
docker compose logs -f base   # suivre le démarrage ; Ctrl-C pour quitter les logs
```

Le port hôte est **5433**, pas 5432 : un PostgreSQL local occupe souvent déjà 5432, et
faire cohabiter deux serveurs sur le même port produit une erreur dont la cause n'est pas
évidente. Le conteneur s'installe donc à côté plutôt qu'à la place.

Les données persistent dans un volume nommé. `docker compose down` arrête le conteneur en
les conservant ; `docker compose down -v` repart réellement de zéro.

Puis appliquer les migrations — le script diagnostique chaque étape et s'arrête au premier
problème en indiquant quoi faire :

```bash
cp .env.example .env      # renseigner PGPASSWORD=alternance
python scripts/initialiser.py --creer
```

## Essayer en une commande

```bash
python scripts/demo.py
```

Enchaîne migrations, corpus de démonstration, indexation et service HTTP, puis ouvre la
recherche sur `http://127.0.0.1:8000` et l'annotation sur `/annotation`.

Sans Docker ni PostgreSQL installé, la même chose sur une base jetable :

```bash
pip install pgserver
python scripts/base_ephemere.py -- python scripts/demo.py
```

La base est créée dans un dossier temporaire et disparaît à l'arrêt. C'est le moyen le plus
court d'essayer l'outil, pas celui pour travailler : rien n'est conservé.

## Premier essai, sans identifiants d'API

Un corpus de démonstration permet d'éprouver la chaîne complète avant d'avoir accès à
l'API :

```bash
python scripts/corpus_demo.py --vider                 # 15 offres ecrites a la main
python scripts/corpus_demo.py --vider --volume 200    # + 200 generees, pour du volume
python scripts/rechercher.py -q "analyse de donnees" --comparer
python scripts/rechercher.py -q "analyse de donnees" \
       --alternance --niveau-max 3 --departements 90,25
```

Les quinze offres écrites à la main portent les cas qui comptent : republications à dédupliquer,
offres hors alternance, métiers sans rapport, champs manquants. `--volume` ajoute des offres
recombinées par-dessus, dont le seul rôle est le volume — quinze offres ne suffisent ni à remplir
un lot d'annotation, ni à donner à l'agent de veille quelque chose à arbitrer. Un dixième d'entre
elles n'a aucune description et un tiers omet le niveau, parce que les annonces réelles sont
souvent incomplètes et que c'est ce qui doit déclencher l'abstention.

Ces offres générées ne remplacent pas des données réelles et ne le prétendent pas : leurs
formulations sont plus régulières que de vraies annonces, et un écart mesuré dessus ne dit rien
de ce qu'on obtiendrait sur France Travail.

`corpus_demo.py` encode les offres qu'il insère. Après une collecte réelle, l'encodage est une
étape à part, parce qu'elle est de loin la plus longue :

```bash
python scripts/indexer.py            # encode les offres sans vecteur, reprend où il s'arrête
python scripts/indexer.py --reajuster  # réajuste l'encodeur et réencode TOUT le corpus
```

L'encodeur TF-IDF est **ajusté une fois, puis conservé** dans `data/encodeur.joblib`. Ce n'est pas
une optimisation : son vocabulaire et la base produite par la SVD dépendent des textes vus, donc
un réajustement définit un autre espace vectoriel dans lequel les vecteurs déjà stockés ne veulent
plus rien dire. Rien ne le signalerait — les scores resteraient plausibles. `--reajuster` est la
seule façon de le refaire, et elle réencode tout le corpus pour cette raison. Le fichier est un
artefact reconstructible, ignoré par git.

Il est aussi rattaché au corpus qui l'a produit : changer de base le fait refuser et réajuster
— sinon, passer de la démonstration aux offres réelles encoderait les secondes avec le
vocabulaire des premières. Et si le corpus double, un avertissement invite à réajuster, sans le
faire d'autorité.

## Interface web

```bash
python scripts/servir.py             # http://127.0.0.1:8000
```

Une page de recherche et l'API sont servies par le même processus. `/sante` indique quel encodeur
est chargé et sur combien d'offres portent les résultats — information nécessaire pour les
interpréter, puisque le repli lexical et le modèle neuronal ne donnent pas les mêmes scores.

Les trois systèmes comparés restent accessibles depuis l'API :

```bash
curl 'http://127.0.0.1:8000/recherche?q=analyse+de+donnees&systeme=S2&k=5'
curl 'http://127.0.0.1:8000/comparer?q=analyse+de+donnees'
```

### Seuil de pertinence

Une recherche peut rendre **moins de résultats que demandé**, et c'est délibéré.

Un filtre sélectif — un seul département, par exemple — écarte les bonnes offres, et la recherche
complète alors jusqu'à `k` avec ce qui reste. Sur « analyse de données » filtrée sur le 90, cela
remontait un boulanger-pâtissier à 0,03 et un plombier à 0,00 : deux offres bien situées, sans
aucun rapport avec la requête. Aucune n'était fausse au regard du filtre — elles n'avaient
simplement rien à y faire.

Deux planchers écartent ces résultats : un absolu à 0,05 et un relatif à 15 % du meilleur score.
Les deux sont nécessaires. Le relatif seul laisse passer du bruit quand le meilleur résultat est
lui-même mauvais ; l'absolu seul ne s'adapte pas aux échelles, un TF-IDF lexical et un modèle
neuronal ne produisant pas les mêmes valeurs.

L'interface indique combien de résultats ont été retenus sur combien de demandés. Rendre `k`
résultats coûte que coûte reviendrait à traiter le nombre comme l'objectif, alors que l'objectif
est la pertinence.

## Poser une question aux offres (RAG)

```bash
ollama pull gemma3:4b                # une fois, après avoir installé https://ollama.com
python scripts/questionner.py "Quelles offres demandent du SQL ?"
python scripts/questionner.py "Quelles offres demandent du SQL ?" --voir-prompt
python scripts/questionner.py "Résume ces offres" --contient SQL
```

La question est réduite à ses mots utiles (« Combien d'offres demandent SQL ? » devient « SQL »), puis
cherchée par le sens et par mots-clés ; les deux classements sont fusionnés par rang et les annonces
republiées à l'identique écartées. La description des offres retenues (5 par défaut, `-k` pour changer)
est écrite dans le prompt, et le modèle répond en citant leur numéro. Le modèle tourne en local :
ni clé, ni compte. `--voir-prompt` montre ce qu'il reçoit sans l'appeler, pour savoir si une
mauvaise réponse vient de la recherche ou du modèle.

**Limites.**

- La vérification porte sur l'existence des offres citées, pas sur la fidélité de la phrase.
- Le modèle ne voit que `k` offres. Pour toutes les obtenir, `--contient` cherche un mot dans la base
  entière : la liste affichée est complète, même si le modèle n'en lit que 12.
- `--contient` cherche le mot exact : « SQL » ne trouve pas « PostgreSQL ».
- Le tri des mots utiles repose sur une liste fixe. Mesuré sur 166 annonces réelles et 10 technologies
  (42 extraits utiles possibles) : « Combien d'offres demandent X ? » passe de 13 à 40 extraits
  contenant le terme, mais une tournure imprévue (« Je voudrais travailler avec X… ») de 24 à 22.
- Aucune évaluation chiffrée des réponses à ce stade : seulement un essai sur cinq questions et le corpus de
  démonstration. `gemma3:4b` y a répondu correctement ; `qwen2.5:3b` ne trouvait pas une offre
  demandant SQL pourtant présente dans son prompt.

## Annotation à l'aveugle

`http://127.0.0.1:8000/annotation` — c'est ici que se construit la référence sur laquelle
reposeront toutes les mesures.

Les résultats des trois systèmes sont fusionnés, dédoublonnés et mélangés **côté serveur**. La
réponse envoyée au navigateur ne contient ni nom de système, ni score, ni rang : rien ne permet
de deviner qui a proposé quoi, et le jugement ne peut donc pas être influencé par la provenance.
Laisser le navigateur mélanger aurait paru équivalent, mais la provenance aurait alors voyagé
dans la charge utile — lisible dans l'inspecteur réseau, et présente dans les données.

L'ordre est tiré d'une graine dérivée de la requête, donc **identique d'une session à l'autre**.
Recharger ne redistribue pas les offres : sans cela, le biais de position ne pourrait plus être
écarté comme explication d'un écart entre systèmes.

| Touche | Effet |
|---|---|
| `P` | pertinente |
| `N` | non pertinente |
| `↵` | passer — laisse l'offre en attente |
| `←` `→` | naviguer, pour revenir sur un jugement |

`Passer` n'est pas « non pertinente » : ne pas savoir juger n'est pas juger négativement, et
confondre les deux transformerait l'indécision en verdict. Un jugement se corrige à tout moment —
les critères s'affinent en annotant, et figer une erreur commise avant d'avoir vu l'ensemble du
lot dégraderait la référence.

La provenance n'est volontairement **pas** stockée : les listes ordonnées de chaque système se
recalculent en rejouant la recherche, seul le jugement humain est irremplaçable. Ne conserver que
lui évite qu'une annotation devienne fausse le jour où le classement change.

## Collecte réelle

Trois plateformes sont ouvertes au projet — voir `src/collecte/sources/` et la note en tête de
`src/collecte/sources/__init__.py` pour ce qui les distingue et pourquoi LinkedIn et Indeed n'en
font pas partie.

**France Travail.** Les identifiants s'obtiennent gratuitement sur
[francetravail.io](https://francetravail.io) : créer une application, activer l'API « Offres
d'emploi v2 », puis les reporter dans `.env` (`FT_CLIENT_ID`, `FT_CLIENT_SECRET`).

```bash
python scripts/collecter.py --mots-cles "alternance data" --publiee-depuis 31 \
       --max 300 --enregistrer
python scripts/collecter.py --rejouer      # retravaille le cache, sans consommer de quota
```

**La Bonne Alternance** (`LBA_API_KEY`, réservé à un usage non lucratif) et **Adzuna**
(`ADZUNA_APP_ID` / `ADZUNA_APP_KEY`, palier gratuit ~1000 appels/mois) s'interrogent via
`--source` :

```bash
python scripts/collecter.py --source labonnealternance --code-rome M1806 --enregistrer
python scripts/collecter.py --source adzuna --mots-cles "alternance data" --enregistrer
```

Chaque adaptateur garde ses propres paramètres pertinents — `--mots-cles` n'a par exemple aucun
effet sur La Bonne Alternance, qui ne recherche que par code ROME, département ou géolocalisation.
`--rejouer` reste réservé à France Travail : le cache disque est écrit dans le format de cette API.

La déduplication par empreinte (intitulé, entreprise, commune) fonctionne entre plateformes sans
rien y ajouter : une même offre republiée sur plusieurs d'entre elles n'entre qu'une fois dans le
corpus. La colonne `source` enregistre où elle a été vue en premier, pas toutes ses diffusions.

`scripts/veiller.py`, une fois lancé, interroge automatiquement **toutes** les sources configurées
pour chaque requête planifiée — le coût réel d'un cycle est donc le budget multiplié par le nombre
de sources disponibles, pas égal au budget.

### Candidater depuis les résultats

Quand la source en fournit une, chaque offre porte une URL de candidature directe — le bouton
« Postuler » de l'interface, ou le champ `url` de `/recherche` et `/comparer`. Volontairement
absente plutôt qu'inventée quand la source n'en donne pas : environ un quart des offres n'a ni
`urlPostulation` ni `urlOrigine` côté France Travail, et l'interface s'en abstient plutôt que de
poser un lien qui ne mènerait nulle part.

## Structure

```
src/collecte/     client API, normalisation, déduplication
src/indexation/   encodage vectoriel, gestion de l'index
src/recherche/    recherche sémantique, filtres, classement
src/generation/   réponses rédigées à partir des offres (RAG), accès au modèle
src/evaluation/   métriques de classement (precision@k, NDCG, MRR)
src/api/          service HTTP et page de recherche
src/agents/       agent de veille (collecte) et agent de qualification
db/migrations/    schéma versionné
data/cache/       réponses API brutes — permet de rejouer sans consommer de quota
data/annotations/ jeu annoté, versionné avec le code
tests/            pytest, en priorité sur la déduplication et les métriques
docs/             cahier des charges, planning, rapport d'évaluation
```

`src/stockage_vectoriel.py` mérite une mention à part : il isole les différences SQL entre
pgvector et le repli en tableau natif. Sans lui, les requêtes codent l'un des deux en dur et
l'autre chemin devient du code mort qui échoue à l'exécution — ce qui s'est produit.

## Tests

```bash
pytest -m "not integration"      # 637 tests, sans base ni modèle — quelques secondes
pytest -m integration            # 18 de plus, avec base — voir plus bas
```

Les tests d'intégration ont besoin d'un vrai PostgreSQL. Une connexion simulée accepte n'importe
quel SQL, y compris invalide : elle ne peut donc pas détecter qu'une requête est fausse. C'est ce
qui avait laissé passer une migration de repli inutilisable, invisible en test unitaire.

```bash
pytest -m integration                                          # base déjà configurée
python scripts/base_ephemere.py -- pytest -m integration       # base jetable, sans Docker
python scripts/base_ephemere.py --sans-pgvector -- pytest -m integration
```

`base_ephemere.py` démarre un PostgreSQL temporaire (`pip install pgserver`, sans droits
administrateur) et l'efface ensuite. Il ne remplace pas la base du projet, qui reste celle de
`docker-compose.yml` ; il sert à ce que les tests d'intégration restent lançables sans
installation.

L'option `--sans-pgvector` est la plus utile : elle reproduit une base où l'extension ne peut pas
être installée, donc le **chemin de repli** — exactement la configuration où le défaut passé était
invisible. Les deux modes doivent produire des scores identiques.

### Intégration continue

`.github/workflows/tests.yml` lance quatre travaux à chaque poussée :

| Travail | Ce qu'il vérifie |
|---|---|
| `unitaires` | la suite sur Python 3.11, 3.12 et 3.13 |
| `integration` | le parcours complet sur `pgvector/pgvector:pg16` **et** `postgres:16` |
| `qualite` | `ruff check` et `ruff format --check` |
| `migrations` | les **deux** variantes 003 s'appliquent et se rejouent |

Le travail `integration` ne se contente pas de lancer des tests : il rejoue le produit. Les onze
points d'entrée sont importés, la chaîne complète est exécutée — préparation, recherche, plan de
veille, qualification — puis le service HTTP est démarré, six requêtes sont annotées par l'API et
l'évaluation est produite. Une erreur d'argument ou un enchaînement impossible n'apparaît que là.

L'aveugle de l'annotation y est vérifié sur la charge utile réellement envoyée, en contrôlant les
**clés** de la réponse. Une recherche de sous-chaîne échouait sur une entreprise nommée « Lambda
Systemes » : le mot « système » y figurait comme donnée légitime. Un garde-fou qui crie au loup
finit par être désactivé, ce qui coûte plus cher que son absence.

Le travail `integration` est celui qui compte : sa matrice exerce les deux dialectes vectoriels à
chaque commit, et une étape **échoue** si la base ne correspond pas au dialecte annoncé. Sans ce
garde-fou, les deux entrées pourraient un jour mesurer la même chose sans que rien ne le signale —
une matrice qui ne teste qu'une variante inspire une confiance qu'elle ne mérite pas.

## Évaluation

Une fois quelques requêtes annotées, la comparaison se calcule :

```bash
python scripts/evaluer.py                          # S0 et S1
python scripts/evaluer.py --alternance --niveau-max 5   # ajoute S2
python scripts/evaluer.py --detail                 # requête par requête
python scripts/evaluer.py --rapport                # écrit docs/EVALUATION.md
```

**S2 n'existe que si des contraintes sont fournies** : sans elles, il n'a rien à appliquer et se
confond avec S1. Le script le signale au lieu de le laisser disparaître silencieusement du
tableau, et le rapport ne liste que les systèmes réellement mesurés.

L'écart à la référence est donné en **valeur absolue** quand S0 est trop bas pour qu'un
pourcentage veuille dire quelque chose. Passer de 0,02 à 0,33 en précision est un fait ; l'annoncer
comme « +1500 % » se lit comme un facteur quinze alors que cela ne traduit qu'une référence qui
n'a presque rien trouvé.

Deux décisions de méthode gouvernent ces chiffres.

Les requêtes dont aucune offre n'a été jugée pertinente sont **écartées** plutôt que comptées à
zéro : les inclure ferait baisser tous les systèmes de la même façon et ne mesurerait que
l'incomplétude de l'annotation, pas leur qualité respective.

Les offres non jugées comptent comme **non pertinentes**, faute de mieux — c'est la convention en
recherche d'information. Elle n'est valide que si l'annotation couvre ce que les systèmes
remontent, d'où le refus d'évaluer plus profond que le lot annoté : au-delà, un système serait
pénalisé pour avoir proposé des offres que personne n'a regardées. La colonne « couverture »
donne la part de résultats effectivement jugés ; basse, elle invalide la mesure plus sûrement
qu'un mauvais score.

Le rapport est produit **y compris si les résultats sont défavorables** à l'approche sémantique.
Une comparaison dont on ne publierait que les issues favorables ne mesure rien.

## Agent de veille

L'API impose un quota : on ne peut pas tout explorer. L'agent choisit, à chaque cycle, quelles
requêtes lancer.

```bash
python scripts/veiller.py --budget 5                     # affiche le plan, ne consomme rien
python scripts/veiller.py --budget 5 --lancer            # collecte réellement
python scripts/veiller.py --budget 5 --lancer --indexer  # collecte puis encode
python scripts/veiller.py --historique                   # ce qu'il a appris
```

Sans `--lancer`, rien n'est appelé : un quota dépensé ne se récupère pas, mieux vaut voir ce que
l'agent compte faire avant qu'il ne le fasse.

### Ordonnancement

`--log-fichier chemin` écrit aussi la sortie dans ce fichier, en plus de la console : sans ça,
une tâche planifiée qui ne conserve pas la sortie console (Windows Task Scheduler, entre autres)
perd tout en silence.

```bash
python scripts/veiller.py --budget 5 --lancer --indexer --log-fichier logs/veille.log
```

Deux comportements existent pour cet usage précis, et pas pour l'usage interactif :

- **`--indexer`** encode les offres neuves dans la foulée. Sans lui, une collecte automatisée
  reste sans effet visible : une offre sans vecteur est exclue de la recherche sémantique. Elle
  remonterait en S0, dont la colonne `recherche_tsv` est générée par la base, mais pas en S1 ni
  en S2 — c'est-à-dire pas là où se joue l'intérêt du projet.
- **Un cycle dont aucun appel n'aboutit sort avec le code 1.** Un ordonnanceur ne lit que le code
  de sortie ; renvoyer 0 après une panne totale — identifiants expirés, quota, réseau — revenait
  à garantir qu'une veille morte ne serait jamais remarquée. Un échec *partiel* reste un succès :
  les coupures ponctuelles sont le régime normal de ces API.

Sous Windows, `scripts/enregistrer_veille.ps1` prépare une tâche planifiée quotidienne (action,
déclencheur, dossier de travail, chemin du venv, journal dans `logs/veille.log`) — l'exécuter est
une action volontaire, à faire une fois sur le poste où la veille doit tourner :

```powershell
powershell -ExecutionPolicy Bypass -File scripts\enregistrer_veille.ps1
```

Après le premier déclenchement, c'est le code de sortie qu'il faut regarder — pas seulement le
journal :

```powershell
Start-ScheduledTask -TaskName "AlternanceFinder-Veille"
(Get-ScheduledTaskInfo -TaskName "AlternanceFinder-Veille").LastTaskResult   # 0 = cycle réussi
```

Trois règles, et la raison de chacune :

| Règle | Pourquoi |
|---|---|
| Ordonner par rendement | Le quota est la ressource rare, pas le nombre d'offres |
| Réserver 30 % aux requêtes jamais lancées | Sans quoi l'agent reste prisonnier de ses premiers tirages |
| Pénaliser la récence | Ré-interroger un segment inchangé ne rapporte que des doublons |

La récompense est `pertinentes / appels` dès qu'une qualification existe, sinon
`offres neuves / appels`. Le choix est global et affiché : deux récompenses de natures
différentes ne se comparent pas.

### Ce que vaut réellement l'agent

Le cahier des charges fixe un critère : à budget égal, découvrir plus qu'une liste fixe. Mesuré
par simulation (`tests/test_veille_simulation.py`), budget de 5 requêtes par cycle :

| | 3 cycles | 6 | 12 | 20 |
|---|---|---|---|---|
| Requêtes productives dispersées | +42 | +102 | +242 | +402 |
| Liste fixe optimale par chance | ×0,12 | ×0,22 | ×0,57 | ×0,74 |

La seconde ligne est celle qui donne sa valeur à la première. Quand la liste fixe tombe juste,
l'agent **perd** — lourdement au début, puis rattrape jusqu'à ×0,87 sur 40 cycles. C'est le prix
de ne pas dépendre du hasard qui a fixé la liste.

Ce que la simulation ne prouve pas : que l'agent fera mieux sur les vraies données. Le monde
simulé est plus régulier que le vrai. Elle vérifie que la politique fait ce qu'elle annonce — pas
qu'elle est bonne.

## Agent de qualification

Juge l'adéquation d'une offre au profil, avec **trois issues** — `retenue`, `ecartee`,
`a_revoir`.

```bash
python scripts/qualifier.py --departements 90,25 --niveau 3
python scripts/qualifier.py --mesurer          # accord et abstention
python scripts/qualifier.py --comparer         # effet de la tolérance
```

`a_revoir` n'est pas un échec. Un agent contraint de trancher sur une offre dont la description
ne dit rien du niveau requis produit une réponse — mais cette réponse n'a aucune valeur, et rien
ne la distingue des autres au moment de lire les résultats. L'abstention est ce qui rend les deux
autres verdicts exploitables.

La mesure rapporte **deux chiffres, jamais fusionnés** : l'accord sur les seuls cas tranchés, et
le taux d'abstention. Une exactitude unique effacerait l'arbitrage — 95 % d'accord avec 30 %
d'abstention vaut mieux que 78 % sans abstention, et une moyenne pondérée les rendrait
indiscernables.

Le piège symétrique est signalé : un agent qui s'abstient partout affiche 100 % d'accord sur zéro
décision. Le chiffre est exact et l'agent inutile.

Les deux erreurs sont comptées séparément, parce qu'elles ne coûtent pas la même chose : écarter
à tort supprime une candidature possible, retenir à tort fait perdre du temps.

**Le juge est remplaçable.** L'architecture prévoit un modèle de langage ; aucun n'est configuré,
et attendre pour construire le reste aurait empêché toute mesure. `JugeRegles` fonctionne hors
ligne et sert de référence à battre — sans elle, un accord de 85 % ne dirait rien, puisqu'un
simple test sur le niveau en obtient peut-être autant.

**La recherche n'en dépend pas.** La qualification enrichit les résultats, elle ne conditionne pas
leur affichage : c'est un critère d'acceptation de la v1, et la raison pour laquelle ce module
n'apparaît nulle part dans le chemin de recherche.

## Performance, et la limite du repli

Mesuré sur les deux dialectes, `k = 10`, p95 après chauffe :

| Corpus | pgvector | repli sans index |
|---|---|---|
| 1 000 offres | 2,9 ms | 126 ms |
| 4 000 offres | 6,6 ms | 483 ms |

Le repli compare la requête à **toutes** les offres, faute d'index : sa latence croît
linéairement et franchit la seconde autour de **8 500 offres**. En deçà de quelques milliers,
se passer de pgvector est tenable ; au-delà, l'extension devient nécessaire et non plus
préférable.

C'est ce qui transforme « le repli est plus lent » en une décision : le projet visant plusieurs
dizaines de milliers d'offres, le repli est un moyen de démarrer, pas un régime permanent.

## Périmètre exclu, et pourquoi

**Candidature automatique.** Techniquement faisable, mais envoyer des candidatures générées sans
relecture dessert le candidat auprès des recruteurs visés.

**Assistant conversationnel.** Le sujet est la qualité du classement et sa mesure, pas une couche
de dialogue. Les projets de ce type sont trop nombreux pour être distinctifs.

**LinkedIn et Indeed**, spécifiquement. L'API Publisher d'Indeed a fermé aux nouveaux comptes en
2022 et a été retirée en 2024 ; ses conditions d'utilisation interdisent l'accès automatisé et son
`robots.txt` bloque `/graphql`. LinkedIn réserve son API à ses partenaires. Contourner l'un ou
l'autre sur un dépôt public montré à des recruteurs serait un passif, pas une démonstration de
compétence.

Ce périmètre exclu ne s'étend plus aux sources multiples en général : la v1 se limitait à une
seule API, mais la restriction visait ces deux plateformes précisément — voir la décision révisée
dans [`docs/CAHIER_DES_CHARGES.md`](docs/CAHIER_DES_CHARGES.md), section « Hors périmètre
(assumé) ». Le projet collecte aujourd'hui sur **France Travail, La Bonne Alternance et Adzuna** ;
`--source` choisit la plateforme (voir « Collecte réelle » ci-dessous), et la déduplication par
empreinte fait qu'une même offre republiée sur plusieurs d'entre elles n'entre qu'une fois dans le
corpus.

## Déploiement

`Dockerfile` et `render.yaml` préparent une démonstration publique sur [Render](https://render.com)
— base Postgres gérée avec `pgvector`, service web construit depuis l'image Docker. Le conteneur
est **stateless par choix** : à chaque démarrage, il reconstruit le corpus de démonstration (offres
fictives, comme dans les captures d'écran ci-dessus) plutôt que de servir les offres réellement
collectées, qui ne quittent jamais le poste local. Pour déployer : créer un compte Render, « New +
→ Blueprint », pointer vers ce dépôt. Le reste (variables `PG*`, extension `pgvector`) est
préconfiguré dans `render.yaml`.

Le `Dockerfile` fait `COPY . .`, ce qui embarquerait `.env` — donc de vrais identifiants France
Travail — dans une couche de l'image si rien ne l'en empêchait. `.dockerignore` l'exclut, avec le
reste de ce qui ne sert pas à l'exécution. Render n'était pas concerné (il construit depuis le
dépôt git, où `.env` n'a jamais été commité) ; un `docker build` lancé en local, si.

## Licence

[MIT](LICENSE).
