# Contexte de travail — alternance-finder

Ce fichier est lu automatiquement au début de chaque session. Il porte ce qui ne se
déduit pas du code : les décisions, les pièges déjà rencontrés, et l'état exact du
chantier en cours.

## Le projet

Moteur de recherche sémantique d'offres d'alternance. Projet de portfolio de
**Belva Samyra Yonta Kenne** (yontabelva@gmail.com, GitHub `KYSyB2006`), dépôt public
`github.com/KYSyB2006/alternance-finder`.

Python 3.11–3.13 · PostgreSQL 16 + pgvector · scikit-learn / sentence-transformers ·
FastAPI. Interface = page statique servie par le même processus (Streamlit a été
abandonné : 23 paquets pour un front qui n'est pas le sujet).

Tout le code, les commentaires et la documentation sont **en français**.

## Règles de travail

**Une affirmation non vérifiée est une hypothèse.** Avant d'écrire un adaptateur
d'API, récupérer la documentation réelle plutôt que deviner la forme des points
d'entrée. Avant d'écrire dans le README qu'une chose fonctionne, l'exécuter.

**Le chemin de repli doit être exécuté, pas seulement écrit.** Un défaut de migration
de repli est resté invisible parce que les tests unitaires utilisaient une connexion
simulée, qui accepte n'importe quel SQL — y compris faux.

**Mes propres outils de vérification se sont trompés trois fois** alors que le code
était juste : un contrôle par sous-chaîne qui criait au loup sur une entreprise nommée
« Lambda Systemes », un vérificateur de syntaxe YAML à la désindentation naïve, une
simulation adverse accidentellement clémente. Quand un garde-fou signale un problème,
douter d'abord du garde-fou.

**Se méfier des nombres qui ressemblent à des résultats.** « +1500 % » venait d'un
dénominateur proche de zéro ; « 100 % d'accord » venait de zéro décision prise. Un
`docs/EVALUATION.md` avait été commité à partir d'annotations fabriquées.

**Corriger le test quand c'est le test qui est faux.** Deux fixtures étaient
arithmétiquement fausses ; la tentation était de déplacer le seuil du code.

`ruff format` a introduit `datetime.UTC` (3.11+) et cassé la testabilité locale :
`UP017` est dans les règles ignorées, on reste sur `timezone.utc`.

## Interdits

- **`.env` ne doit jamais être commité** — il contient de vrais identifiants France
  Travail. Vérifié absent de tout l'historique. Un secret poussé sur GitHub doit être
  **révoqué**, pas seulement supprimé : l'historique le conserve.
- **`docs/EVALUATION.md` reste ignoré par git** tant qu'il n'est pas construit sur de
  vraies annotations faites à la main. `git add -f` seulement à ce moment-là.
- **Indeed et LinkedIn ne doivent pas être moissonnés.** L'API Publisher d'Indeed a
  fermé aux nouveaux comptes en 2022 et a été retirée en 2024 ; ses CGU interdisent
  l'accès automatisé et son `robots.txt` bloque `/graphql`. LinkedIn est réservé aux
  partenaires. Du code de contournement sur un dépôt public montré à des recruteurs
  est un passif.
- **La Bonne Alternance** est gratuite mais **à usage non lucratif uniquement**.

## Invariants d'architecture

**Déduplication** : empreinte SHA-256 sur le triplet normalisé
(intitulé, entreprise, commune) — ni description, ni date, ni identifiant source,
puisque c'est ce qui varie entre republications. Contrainte UNIQUE en base +
`ON CONFLICT DO NOTHING RETURNING id`, qui donne gratuitement le compte inséré/ignoré.
Cette propriété fait que l'agrégation multi-plateformes fonctionne sans rien ajouter.

**Deux dialectes vectoriels** : pgvector (`vector(384)`, HNSW, `<=>`) et repli
`double precision[]` (produit scalaire par `unnest(a,b)`), unifiés par
`src/stockage_vectoriel.py`. Les vecteurs étant normalisés, cosinus = produit
scalaire, donc les deux dialectes doivent produire des scores **identiques à la
précision de stockage près, et le même ordre**. Pas « identiques » tout court : la
formulation d'origine était fausse et masquait un vrai défaut. pgvector range la
colonne en `float4`, le repli en `float8` ; sur 384 composantes l'écart atteint
~10⁻⁷, ce qui suffit à faire permuter deux offres quasi ex æquo — constaté en
interrogeant les deux bases sur la même requête. D'où `ordonner_deterministe` dans
`moteur.py`, qui tient pour égales deux distances séparées de moins de `1e-6` et
départage par identifiant. Ce départage est en Python et **pas** dans le `ORDER BY` :
mesuré, `ORDER BY distance, id` prive pgvector de son index HNSW (le plan passe de
`Index Scan` à un tri complet, 1,8 ms constants → 5,4 ms sur 6 000 offres).
Limite résiduelle assumée : un écart *réel* voisin de `1e-6` peut encore tomber
d'un côté du seuil dans un dialecte et de l'autre dans le second. Le bruit mesuré
étant descendu à 1,3·10⁻⁷, la fenêtre est étroite, mais elle n'est pas nulle.
Ne pas indexer les vecteurs dégénérés (nuls) : pgvector renvoie NaN, le repli
renvoie 1.0.

**Un seul encodeur, ajusté une fois et conservé** : `EncodeurTfidf` dépend du
corpus vu — vocabulaire, et surtout base produite par la SVD tronquée, dont
même le signe des axes n'est pas fixé. Deux ajustements sur des corpus
différents ne définissent donc pas le même espace, et les vecteurs déjà en base
n'y veulent plus rien dire. Rien ne le signale : les scores restent plausibles.
Mesuré sur le corpus de démonstration, après un élargissement de 9 % : cosinus
**−0,14** entre l'ancien et le nouveau vecteur d'une même offre, premier écran
de résultats entièrement différent. L'encodeur est donc écrit dans
`data/encodeur.joblib` (`src/indexation/persistance.py`) et **rechargé**, jamais
réajusté implicitement. `indexer.py --reajuster` est la seule voie, et elle
efface tous les vecteurs pour tout réencoder. Trois scripts construisaient
chacun le leur — `indexer.py`, `servir.py`, `corpus_demo.py` — et deux
l'ajustaient sur les seules offres *sans vecteur*, c'est-à-dire sur une poignée
de textes dès la deuxième indexation. Tout passe maintenant par
`indexer.indexer_offres`. Ne pas rétablir un ajustement local « pour aller plus
vite » : c'est le défaut qui a rendu la démonstration fausse sans jamais lever
d'erreur.

Conserver l'encodeur crée le défaut symétrique, et il a fallu le corriger
ensuite : un fichier qui ne sait pas d'où il vient est rechargé devant
n'importe quel corpus. Passer de la démonstration — offres fictives — aux
vraies offres encodait donc les secondes avec le vocabulaire des premières.
La signature porte maintenant `base` (nom de la base) et `ajuste_sur` (nombre
de textes vus) : base différente → refus et réajustement ; corpus au moins
deux fois plus grand ou plus petit → avertissement, sans réajustement
d'autorité, puisque réajuster invalide tous les vecteurs stockés. Et
`corpus_demo.py --vider` efface l'encodeur avec le corpus qu'il tronque.

**Quatre** points d'entrée construisaient un encodeur, pas trois : `rechercher.py`
avait été manqué au premier passage, et il ajustait le sien — donc encodait la
requête de la ligne de commande dans un autre espace que les vecteurs stockés,
dès que le corpus avait bougé. Tout passe désormais par
`indexer.obtenir_encodeur`, seule fonction qui construit ou recharge un
encodeur. Y ajouter un cinquième chemin d'ajustement rouvre le défaut.
`_corpus_complet` trie par `id` avant son `LIMIT` : sans `ORDER BY`, PostgreSQL
n'est pas tenu de rendre le même sous-ensemble d'une exécution à l'autre, et
passé 5 000 offres deux ajustements auraient vu deux corpus différents.

**Annotation à l'aveugle** : fusion, mélange et graine dérivée de la requête, le tout
**côté serveur**. La provenance ne part jamais dans le navigateur. Graine par SHA-256,
pas `hash()`, qui est randomisé à chaque processus.

**Planchers de pertinence** : absolu 0,05 et relatif 15 % du meilleur score. Une
recherche peut rendre moins de `k` résultats, c'est délibéré — c'est le correctif du
défaut signalé par Samyra (« il manque de pertinence entre les résultats et les
filtres passés »).

**Abstention de l'agent de qualification** : trois verdicts (`retenue`, `ecartee`,
`a_revoir`). Accord et taux d'abstention sont rapportés séparément, jamais fusionnés.

## État

637 tests unitaires + 18 d'intégration, 97 % de couverture
(`pytest -m "not integration" --cov=src`, mesure verifiee et non plus affirmee —
la CI l'echoue desormais sous 95 %). **Ce compte se périme à chaque chantier** :
il a été écrit 520, puis 560, et valait 593 au moment où on l'a recompté. Le
recompter (`pytest --collect-only -v | grep -c ::`) avant de le citer, ici comme
dans le README. CI verte
(`.github/workflows/tests.yml`, quatre
travaux : unitaires sur 3.11/3.12/3.13, intégration sur les deux dialectes, qualité
ruff, migrations). Audit des critères d'acceptation dans `docs/ACCEPTATION.md` :
4 sur 8 pleinement atteints.

Latence mesurée : pgvector 2,9 ms (1 000 offres) → 6,6 ms (4 000) ; repli 126 ms →
483 ms, croissance linéaire, franchit la seconde vers **8 500 offres**.

```bash
pytest -m "not integration"                                    # rapide, sans base
python scripts/base_ephemere.py -- pytest -m integration       # base jetable
python scripts/base_ephemere.py --sans-pgvector -- pytest -m integration
ruff check . && ruff format --check .
```

## Chantier terminé : ouverture aux sources multiples

Demande de Samyra : « connecter l'application à un maximum de jobboards ». Après
examen des conditions d'utilisation, périmètre retenu avec elle :
**La Bonne Alternance + Adzuna**, en plus de France Travail. Elle a aussi choisi de
**garder la décision d'origine du cahier des charges** (§ « Sources multiples », qui
excluait le multi-source) et d'y **ajouter une note de révision** expliquant le
changement, plutôt que de réécrire l'historique — fait dans `docs/CAHIER_DES_CHARGES.md`.

Tout ce qui suivait dans « reste à faire » est fait, testé (unitaire + intégration
sur les deux dialectes) et vérifié avec `ruff` :

- `src/collecte/sources/labonnealternance.py`, `adzuna.py`, `france_travail.py` —
  trois adaptateurs au protocole `Source` commun. Paramètres et authentification de
  La Bonne Alternance confirmés depuis le code source du SDK officiel
  (`mission-apprentissage/api-apprentissage`, révision `6b2d5a3`) plutôt que devinés —
  voir l'en-tête du module. **Reste une hypothèse non vérifiée sur un compte réel** :
  la forme exacte de `workplace.location` dans la réponse (adresse complète ou
  commune seule ? `geopoint` bien en `[longitude, latitude]` ?) — à corriger au
  premier appel avec un vrai jeton `LBA_API_KEY`.
- `scripts/collecter.py` — nouveau `--source {france_travail,labonnealternance,adzuna}`.
  `--rejouer` reste réservé à France Travail (le cache disque est dans son format).
- `scripts/veiller.py` — corrige au passage un bug réel : `ClientFranceTravail()`
  était instancié **sans les identifiants requis par son constructeur**, une
  régression invisible tant que `--lancer` n'avait jamais été exécuté en pratique.
  L'agent lance maintenant chaque requête planifiée contre **toutes** les sources
  configurées (`collecte.sources.depuis_environnement`) : le coût réel d'un cycle est
  le budget multiplié par le nombre de sources disponibles, pas égal au budget — voir
  la note en tête du script.
- `.env.example` — `LBA_API_KEY`, `ADZUNA_APP_ID`, `ADZUNA_APP_KEY`.
- Tests : `tests/test_source_labonnealternance.py`, `test_source_adzuna.py`,
  `test_source_france_travail.py`, `test_sources_init.py`. Corrigé au passage :
  `tests/test_depot.py` et `tests/test_integration.py` étaient écrits avant la colonne
  `source` et ne l'exerçaient pas — `pytest -m integration` échouait sur les deux
  dialectes avant correction (`UndefinedColumn: source`).
- Migration 004 appliquée et vérifiée via `base_ephemere.py` sur les deux dialectes ;
  suite complète (`pytest -m "not integration"`, `pytest -m integration` × 2 dialectes,
  `ruff check`, `ruff format --check`) verte.

**Correction a posteriori (chantier suivant) :** l'affirmation ci-dessus — README
reproductible « jamais commencé » — était fausse. `README.md` existe, à la racine, et
couvre l'installation, la démo, l'annotation, la collecte, l'évaluation et les deux
agents. `docs/ACCEPTATION.md` marque déjà le critère 8 comme atteint. D'où venait
l'erreur : non vérifié, pas volontairement inventé. Rien n'a été commité : les
fichiers listés ci-dessus sont modifiés ou nouveaux dans l'arbre de travail, à
relire avant `git add`.

Intention de conception tenue : chaque API garde ses paramètres, sa pagination, ses
quotas et son format **enfermés dans son adaptateur**. Ce qui en sort est une liste
d'`Offre` déjà normalisées. Sinon la différence entre plateformes remonte dans toute
la chaîne, et chaque nouvelle source oblige à toucher le dépôt, l'indexation et la
recherche.

## Rafraîchissement visuel de l'interface

`src/api/statique/index.html` et `annotation.html` ont reçu un passage design
(demande de Samyra, « le rendu le plus fonctionnel et moderne possible ») :
polices Inter/JetBrains Mono via Google Fonts, favicon en data URI, bascule
clair/sombre manuelle persistée (`localStorage`) en plus du `prefers-color-scheme`
déjà présent, halo de dégradé discret en fond d'en-tête, résultats colorés par
palier de pertinence, spinner de chargement sur les boutons d'action, et grille
responsive qui place les trois systèmes côte à côte en mode comparaison sur
écran large plutôt qu'empilés.

**Dépendance externe assumée, à connaître** : les polices sont chargées depuis
Google Fonts (CDN), donc l'interface a désormais besoin du réseau pour son rendu
typographique optimal — elle reste utilisable sans (repli sur la pile système
déjà en place), mais ce n'est plus strictement hors-ligne comme le reste du
projet le revendique ailleurs. Aucun ID ni classe utilisé par le JavaScript
existant n'a été renommé ; vérifié par un contrôle automatique (balance des
balises/accolades, IDs dupliqués, références JS orphelines) faute de pouvoir
prendre une capture d'écran dans cet environnement — **à relire visuellement
avant de considérer le rendu acquis.**

## Chantier terminé : candidater depuis les résultats, et audit du projet

Demande de Samyra : que chaque offre permette de candidater. `Offre.url` traverse
maintenant toute la chaîne — les trois adaptateurs (`contact.urlPostulation` /
`origineOffre.urlOrigine` pour France Travail, `apply.url` pour La Bonne Alternance,
`redirect_url` pour Adzuna, tous vérifiés sur des réponses réelles, pas devinés),
migration 005 (`db/migrations/005_url_candidature.sql`), `depot.py`, `moteur.py`
(`Resultat.url` dans les trois requêtes), `service.py` (`ResultatSortie.url`), et un
bouton « Postuler » dans `index.html` qui ne s'affiche que si l'URL existe — pas de
lien inventé pour les offres qui n'en ont pas.

Trois défauts réels trouvés en exécutant plutôt qu'en relisant, dans l'esprit de ce
fichier :

- **`scripts/corpus_demo.py` ne posait jamais d'URL.** Le corpus de démonstration
  construit des offres au format France Travail mais sans clé `contact` ni
  `origineOffre` — `depuis_reponse_api` y lisait donc toujours `None`. Conséquence
  concrète : `python scripts/demo.py`, le point d'entrée « essayer en une commande »
  du README, ne pouvait **jamais** montrer le bouton Postuler, quel que soit l'état
  du reste du code. Corrigé : 75 % des offres générées portent maintenant une URL
  `https://example.com/offre/DEMOxxx` (domaine réservé IANA, aucune ambiguïté sur
  son caractère fictif), 25 % restent sans, pour que l'absence du bouton reste elle
  aussi démontrable — proportion calquée sur les ~74 % observés côté France Travail
  réel. Trouvé en interrogeant l'app en direct (JS dans le navigateur, pas en
  relisant le code) : les résultats renvoyés avaient des titres et entreprises
  manifestement fictifs (« Nu Digital », « Xi Analytics »), aucun ne portait d'URL,
  et une recherche sur un nom d'entreprise réel du cache ne renvoyait rien — la base
  active était le corpus de démo, pas les offres collectées.
- **La base éphémère de test n'appliquait pas la migration 005.** `base_vierge` et
  `test_migrations_sont_idempotentes` dans `tests/test_integration.py` listaient les
  fichiers de migration à la main, liste arrêtée à `004_source_multiple.sql`.
  Résultat : `pytest -m integration` échouait sur les **deux dialectes** avec
  `UndefinedColumn: url` — le même genre de défaut que celui déjà noté plus haut
  pour la colonne `source`, qui s'était reproduit pour la même raison structurelle.
  Corrigé en profondeur plutôt qu'en ajoutant une ligne : les deux fixtures
  découvrent maintenant les migrations par glob (`sorted(MIGRATIONS.glob("*.sql"))`),
  comme le fait déjà `scripts/initialiser.py` — une migration 006 ne pourra plus
  être oubliée de la même façon.
- **Le README avait dérivé de l'état réel du dépôt.** Il affirmait encore une seule
  source (« Sources multiples : une seule API en v1 »), alors que le chantier
  précédent avait ouvert trois plateformes ; il ne mentionnait pas le bouton
  Postuler ; son compte de tests (520) datait d'avant plusieurs ajouts. Corrigé :
  section « Périmètre exclu » resserrée sur LinkedIn et Indeed spécifiquement (avec
  renvoi vers la décision révisée du cahier des charges plutôt qu'une duplication),
  section « Collecte réelle » étendue aux trois sources et à l'URL de candidature,
  compte de tests mis à jour (560).

État vérifié à la fin de ce chantier, pas affirmé : `pytest -m "not integration"` —
560 tests, verts. `pytest -m integration` sur les deux dialectes (base éphémère,
`pip install pgserver`) — 16 tests, verts (pgvector), 15 verts + 1 ignoré (repli
tableau, le repli n'a pas d'index à créer). `ruff check` et `ruff format --check` —
verts. `scikit-learn` n'était pas installé dans l'environnement d'exécution de cette
session ; installé pour lever le seul échec restant (`test_moteur_accepte_un_encodeur_ajuste`),
qui n'était pas un défaut du projet.

## Chantier terminé : déploiement, et vérification complète du dépôt

Entre-temps et hors des notes ci-dessus, le dépôt a reçu : `LICENSE` (MIT, au nom de
Belva Samyra Yonta Kenne), `Dockerfile` + `render.yaml` pour une démonstration
publique sur Render, un compteur d'avancement de l'annotation, des captures d'écran
dans le README, et `--log-fichier` sur la veille. **L'arbre de travail est propre :
tout est commité**, contrairement à ce que disait la note « Rien n'a été commité »
plus haut, qui décrivait un instantané depuis dépassé.

Vérification menée en exécutant, pas en relisant — `pytest` unitaire (593, verts),
intégration sur les deux dialectes (16 verts / 15 verts + 1 ignoré), `ruff check` et
`ruff format --check` verts, et le produit interrogé en direct (`demo.py`, `servir.py`,
`/sante` → corpus 214 et index vectoriel actif, `/recherche` et `/comparer` qui
répondent, URL de candidature présente sur une partie des résultats seulement, comme
prévu). Trois défauts trouvés, tous corrigés :

- **`.dockerignore` était absent alors que le `Dockerfile` fait `COPY . .`.** Un
  `docker build` lancé sur le poste local embarquait donc `.env` — les vrais
  identifiants France Travail — dans une couche de l'image, et supprimer le fichier
  dans une couche ultérieure ne l'aurait pas effacé : les couches précédentes le
  conservent, exactement comme l'historique git. Render n'était pas exposé (il
  construit depuis le dépôt, où `.env` n'a jamais été commité — revérifié sur tout
  l'historique). Deux pièges de syntaxe à retenir, expliqués dans le fichier : Docker
  ne lit pas `.gitignore`, et ses motifs sont ancrés à la racine du contexte, donc
  `__pycache__` seul ne couvre pas `src/__pycache__` — d'où les préfixes `**/`.
- **Le compte de tests avait de nouveau dérivé** (560 affiché, 593 réel). Corrigé dans
  le README, et la section « État » porte maintenant la consigne de le recompter
  plutôt que de le recopier — c'est la troisième fois que ce chiffre se périme.
- **Le README renvoyait à `compose.yml`**, le fichier s'appelle `docker-compose.yml`.

## Chantier terminé : inspection de fond

Passe sur ce que les chantiers précédents n'avaient pas exercé — SQL, invariants,
CI, interface. Tiennent, vérifiés en exécutant : la déduplication (même empreinte
malgré casse, espaces et accents), l'aveugle de l'annotation (charge utile réelle
de `/annotation/lot` inspectée : aucune provenance, ordre stable par requête), le
SQL (tout le chemin de requête paramétré ; seules les scripts d'administration
interpolent, sur des constantes), les quatre travaux de CI, les deux pages
statiques (aucun ID dupliqué, aucune référence JS orpheline). Trois défauts
corrigés :

- **Les deux dialectes ne rendaient pas le même ordre.** Détail dans l'invariant
  plus haut. Cause : `.6f` dans `stockage_vectoriel.parametre`, plus le `float4`
  de pgvector. Effet mesuré avant/après sur les mêmes requêtes : écart de score
  6,5·10⁻⁷ et 2 ordres sur 3 divergents → 1,3·10⁻⁷ et 3 ordres sur 3 identiques.
  **Le premier correctif était faux** : le départage quantifiait (`round(d/1e-6)`),
  ce qui sépare deux valeurs proches dès qu'elles encadrent une frontière de
  palier. Le test écrit en même temps l'a attrapé — c'est le seul motif pour
  lequel il a échoué. Remplacé par un groupement par proximité.
- **La docstring de `/comparer`** décrivait un mélange « côté client », la
  conception abandonnée justement parce qu'elle laisse la provenance lisible dans
  l'inspecteur réseau. Le code était juste, le commentaire trompeur.
- **`.env.example` déclarait `LLM_API_KEY`**, lue par aucune ligne : l'agent de
  qualification décide sur des règles et un score, sans service externe.

## Chantier terminé : ordonnancement de la collecte (critère 1)

Le script `scripts/enregistrer_veille.ps1` existait déjà. Le problème n'était pas
d'écrire la tâche planifiée mais de rendre le cycle **utilisable sans
surveillance**, ce que l'exécution a démenti trois fois :

- **Un cycle entièrement en échec renvoyait 0.** Identifiants expirés, quota
  dépassé, réseau coupé : le script journalisait chaque échec, affichait
  « 0 offre neuve », et sortait en succès. Le Planificateur n'affiche que le code
  de sortie — une veille morte serait restée verte indéfiniment. `veiller.py`
  renvoie maintenant 1 quand *aucune* des tentatives requête×source n'aboutit.
  Un échec partiel reste un succès : les quotas et coupures ponctuelles sont le
  régime normal de ces API, et alerter dessus rendrait l'alerte inaudible.
- **La chaîne s'arrêtait à la collecte.** La tâche ne lançait que `veiller.py`,
  qui concluait « Indexer ensuite : … ». Les offres collectées chaque nuit
  n'obtenaient donc jamais de vecteur : visibles en S0 (`recherche_tsv` est une
  colonne générée), invisibles en S1 et S2. D'où `--indexer`, dans le même
  processus — un sous-processus aurait écrit sur le vrai descripteur de fichier
  et contourné le `Tee`, donc laissé le journal muet.
- **L'espace vectoriel dérivait à chaque ajout.** Détail dans l'invariant plus
  haut ; c'est le défaut le plus grave des trois, et il précédait ce chantier.
  Sans lui, automatiser la collecte aurait *dégradé* le produit chaque nuit.

Vérifié en exécutant, pas en relisant : les quatre scénarios de sortie
(simulation → 0, aucune source → 1, panne totale → 1, cycle normal → 0), et la
stabilité de bout en bout — indexation jour 1, ajout de 60 offres, réindexation
jour 2, service redémarré : **écart de score nul** sur les offres communes, là
où la même expérience donnait un classement entièrement différent avant.

## Chantier terminé : questions-réponses sur les offres (RAG)

`src/generation/` (`rag.py`, `llm.py`) et `scripts/questionner.py`. Le modèle est
derrière le protocole `ModeleLangage` ; Ollama est la seule implémentation.
L'encodeur vient de `rechercher.construire_encodeur`, donc d'`obtenir_encodeur` :
aucun nouveau chemin d'ajustement.

- **La description est relue en base**, `Resultat` ne la portant pas : sans elle, le
  modèle ne peut pas connaître les compétences demandées.
- **`fiable` ne veut pas dire « vrai »** : les offres citées existent, rien de plus.
  Une réponse « [1] Je ne trouve pas… », obtenue d'un vrai modèle, passait pour
  fiable ; corrigé et testé.
- **`--contient MOT` pour les questions exhaustives** : la liste vient de S0 sans limite
  (`recherche_mots_cles(k=None)`), pas du modèle, qui n'en lit que 12
  (`MAX_OFFRES_FILTREES`). Mot exact : « SQL » ne trouve pas « PostgreSQL ».
- **Recherche hybride** (`mots_utiles`, `fusionner`) : S1 et S0 sur la question réduite à
  ses mots utiles, fusion par rang. Envoyer la phrase entière à S0 ne sert à rien :
  `plainto_tsquery` exige tous les mots. S0/S1/S2 eux-mêmes ne changent pas, ce sont les
  systèmes que l'évaluation compare. Mesure sur 166 annonces réelles, 10 technologies,
  42 extraits utiles possibles : 13 → 40 sur « Combien d'offres demandent X ? », mais
  24 → 22 sur une tournure imprévue. La liste `MOTS_DE_QUESTION` est la limite.
- **Un encodeur périmé passait inaperçu** : ajusté sur 231 offres, corpus de 2 362, et une
  signature sans `ajuste_sur`, donc aucune alerte. L'absence d'information alerte désormais.
- **Défaut connu, non corrigé** : `normaliser` ne décode pas les entités HTML, donc
  « Junior &amp; Data » et « Junior & Data » ont deux empreintes. Le corriger change les
  empreintes stockées : il faudra une migration.
- **Modèle par défaut choisi sur cinq questions** et le corpus de démonstration :
  un essai, pas une évaluation. Ne pas en tirer de pourcentage.
- Le RAG n'est pas branché sur l'API ni sur l'interface web.

## Chantiers à elle, hors code

200 couples annotés à la main (critères 4 et 5) — le seul travail que rien ne
peut faire à sa place, puisque c'est le jeu de référence. Identifiants France
Travail : fait. LICENSE : fait (MIT). Ordonnancement : le code est prêt et
vérifié, reste à **exécuter** `enregistrer_veille.ps1` sur son poste, ce qui
demande une session Windows.
