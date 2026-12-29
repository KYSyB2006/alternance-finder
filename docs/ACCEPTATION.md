# Audit des critères d'acceptation de la v1

Confrontation du code livré aux huit critères du cahier des charges, §9.

Ce document dit aussi ce qui **n'est pas** atteint. Un audit qui ne conclurait
qu'à la conformité n'aurait pas été fait : il aurait été rédigé.

| # | Critère | État |
|---|---|---|
| 1 | Collecte planifiée, sans intervention manuelle | Atteint **côté code** — reste à enregistrer la tâche sur le poste |
| 2 | Déduplication couverte par des tests, cas limites compris | Atteint |
| 3 | Requête classée en moins d'une seconde | Atteint **sous condition** — voir la limite mesurée |
| 4 | Jeu annoté d'au moins 200 couples | **Non atteint** — dispositif prêt, annotation à faire |
| 5 | Trois systèmes comparés, chiffres publiés | Partiellement — mécanique prête, chiffres réels en attente de 4 |
| 6 | Verdict à trois issues avec justification | Atteint |
| 7 | Système interrogeable sans qualification | Atteint |
| 8 | README reproductible par un tiers | Atteint |

Quatre critères sur huit sont pleinement atteints. Deux dépendent d'un travail
d'annotation qui ne peut pas être automatisé — c'est le propos même du jeu de
référence. Un est conditionné à la taille du corpus. Le premier ne dépend plus
que d'une commande à exécuter une fois sur le poste.

---

## 1 — Ce qui manquait n'était pas la tâche planifiée

Le script d'enregistrement existait déjà. Ce qui empêchait de parler de collecte
« sans intervention manuelle », c'est ce que trois exécutions ont montré :

- **Un cycle entièrement en échec renvoyait 0.** Un ordonnanceur ne lit que le
  code de sortie : une veille morte — identifiants expirés, quota, réseau —
  serait restée verte indéfiniment. `veiller.py` renvoie maintenant 1 quand
  aucune tentative requête×source n'aboutit, et 0 sur un échec partiel.
- **La chaîne s'arrêtait à la collecte.** Les offres ramenées chaque nuit
  n'étaient jamais encodées, donc invisibles à la recherche sémantique.
  `--indexer` enchaîne l'encodage dans le même processus, pour que le journal
  en garde trace.
- **L'espace vectoriel dérivait à chaque ajout d'offres.** L'encodeur TF-IDF
  était réajusté par trois scripts différents, dont deux sur les seules offres
  restant à encoder. Un réajustement définit une autre base : mesuré sur le
  corpus de démonstration, cosinus **−0,14** entre l'ancien et le nouveau
  vecteur d'une même offre après un élargissement de 9 %, et un premier écran
  de résultats entièrement différent. Sans correction, automatiser la collecte
  aurait dégradé le produit chaque nuit au lieu de l'enrichir.

Vérifié après correction : indexation d'un corpus, ajout de 60 offres,
réindexation, service redémarré — **écart de score nul** sur les offres
communes aux deux relevés.

Ce qui reste manuel : exécuter `enregistrer_veille.ps1` une fois, sur le poste
où la veille doit tourner. Enregistrer une tâche planifiée à la place de
quelqu'un, sur sa machine, n'est pas quelque chose qu'un dépôt peut faire.

---

## 3 — Latence, et la limite qu'elle impose

Mesuré sur les deux dialectes, vecteurs de dimension 384, `k = 10`, p95 sur
sept exécutions après chauffe.

| Corpus | pgvector | repli sans index |
|---|---|---|
| 1 000 offres | 2,9 ms | 126 ms |
| 4 000 offres | 6,6 ms | 483 ms |

Le repli croît **linéairement** — il compare la requête à toutes les offres,
faute d'index. En prolongeant la pente mesurée, il franchit la seconde autour
de **8 500 offres**.

C'est une limite chiffrée, et elle change une décision : tant que le corpus
reste sous quelques milliers d'offres, se passer de pgvector est tenable. Au-delà,
le critère d'acceptation n'est plus tenu et l'extension devient nécessaire, pas
préférable. Le projet visant plusieurs dizaines de milliers d'offres, le repli
est un moyen de démarrer, pas un régime permanent.

pgvector reste sous 7 ms à 4 000 offres, soit environ **70 fois plus rapide** —
l'index HNSW rend la recherche sous-linéaire.

À noter : l'ajustement de l'encodeur TF-IDF prend environ 3,7 s. Il a lieu une
fois au démarrage du service, pas à chaque requête, et n'entre donc pas dans la
latence mesurée. Le faire par requête rendrait le service inutilisable — c'est
la raison de l'injection au démarrage.

## 7 — Découplage vérifié, pas seulement affirmé

Le critère demande que la recherche fonctionne sans l'agent de qualification.
Vérifié de deux façons :

- table `qualification` vidée, recherche relancée : elle répond ;
- aucun module de `src/recherche/` ni `src/api/service.py` ne mentionne
  `qualification`.

La seconde vérification compte davantage. La première pourrait passer par
chance — un import inutilisé n'échoue pas — alors que l'absence de couplage
dans le code interdit la dépendance plutôt que de constater qu'elle ne s'est
pas manifestée.

## 6 — Verdicts justifiés

Sur le corpus de démonstration : 14 verdicts, 14 justifications non vides.
Un verdict sans justification n'est pas contestable, donc pas vérifiable.

## 1 — Ce qui manque : l'ordonnancement

`scripts/veiller.py` fait tourner un cycle de collecte, mais rien ne le
déclenche automatiquement. Le critère demande une collecte « sans
intervention manuelle ».

Ce n'est pas du code applicatif : c'est une tâche planifiée du système.
`scripts/enregistrer_veille.ps1` **prépare** cette tâche sous Windows —
il vérifie que le venv existe, écrit le journal dans `logs/veille.log`
(via `veiller.py --log-fichier`) et enregistre un déclenchement quotidien :

```powershell
powershell -ExecutionPolicy Bypass -File scripts\enregistrer_veille.ps1
```

Sous Linux ou macOS, une ligne de `crontab` équivalente, non automatisée par
un script du dépôt :

```
0 7 * * * cd /chemin/vers/alternance-finder && python scripts/veiller.py --budget 5 --lancer --log-fichier logs/veille.log
```

Préparer la tâche n'est pas l'enregistrer : exécuter `enregistrer_veille.ps1`
est une action volontaire, à faire une fois sur le poste où la veille doit
tourner, et personne ne l'a encore fait. Tant que cette tâche n'est pas
enregistrée et vérifiée sur au moins quelques jours, le critère n'est pas
tenu. L'écrire dans la documentation ne le tient pas non plus.

## 4 et 5 — Ce qui dépend de l'annotation

Le dispositif est complet : interface à l'aveugle, stockage des jugements,
calcul des métriques, rapport. Il manque les jugements eux-mêmes.

Deux cents couples annotés représentent environ vingt requêtes à dix offres.
C'est un travail humain, et c'est précisément ce qui donne sa valeur au jeu de
référence : automatiser cette étape reviendrait à faire noter le système par
lui-même.

Tant que ce jeu n'existe pas, les chiffres produits par `scripts/evaluer.py`
portent sur un échantillon trop petit — le script le signale de lui-même
plutôt que de laisser lire un tableau comme un résultat.

---

## Reproduire cet audit

```bash
python scripts/base_ephemere.py -- python scripts/demo.py --sans-service
python scripts/qualifier.py --departements 90,25
python scripts/evaluer.py --detail
```

Les mesures de latence proviennent d'un corpus synthétique de vecteurs
aléatoires normalisés, inséré directement en base pour isoler le coût de la
recherche de celui de l'encodage.
