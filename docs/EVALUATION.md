# Évaluation des systèmes de recherche

Généré le 31/07/2026 · encodeur `tfidf-char35-svd384` · profondeur k = 8

## Ce qui est mesuré

3 système(s) sur les mêmes requêtes, confrontés aux mêmes jugements humains :

| Système | Description |
|---|---|
| S0 | Recherche par mots-clés — la référence à battre |
| S1 | Similarité sémantique seule |
| S2 | Sémantique plus filtres symboliques |

Contraintes appliquées : alternance uniquement · niveau ≤ bac+5.

Les jugements viennent d'une annotation à l'aveugle : au moment de juger, la provenance des offres n'était pas connue, les résultats des systèmes ayant été fusionnés et mélangés côté serveur.

## Résultats

| Système | Precision@8 | Rappel@8 | NDCG@8 | MRR | Couverture |
|---|---|---|---|---|---|
| S0 | 0.021 | 0.056 | 0.078 | 0.167 | 100% |
| S1 | 0.333 | 0.889 | 0.641 | 0.639 | 81% |
| S2 | 0.250 | 0.667 | 0.557 | 0.700 | 77% |

Sur 6 requête(s) évaluée(s).

### Écart à la référence

- **S1** : +0.312 de précision par rapport à S0 (0.021 → 0.333). L'écart relatif n'est pas rapporté : la référence est trop basse pour qu'un pourcentage veuille dire quelque chose.
- **S2** : +0.229 de précision par rapport à S0 (0.021 → 0.250). L'écart relatif n'est pas rapporté : la référence est trop basse pour qu'un pourcentage veuille dire quelque chose.

## Réserves

Elles figurent ici et non en note de bas de page : une mesure fragile présentée sans réserve est plus trompeuse qu'une mesure absente, puisqu'elle a l'apparence d'un résultat.

- La reference S0 n'atteint que 0.021 de precision. L'ecart relatif n'est pas rapporte : divise par un denominateur aussi petit, il afficherait un gain spectaculaire sans que la difference reelle le soit. Lire l'ecart absolu.
- S1 : 81% de ses resultats sont juges (9 non juge(s)). Les offres non jugees comptent comme non pertinentes, ce qui sous-estime ce systeme.
- S2 : 77% de ses resultats sont juges (11 non juge(s)). Les offres non jugees comptent comme non pertinentes, ce qui sous-estime ce systeme.

## Comment lire la couverture

Les offres non jugées comptent comme non pertinentes, faute de mieux — c'est la convention en recherche d'information. La colonne « couverture » indique la part des résultats effectivement jugés : basse, elle invalide la mesure plus sûrement qu'un mauvais score, car elle signale qu'on mesure surtout l'absence d'annotation.

## Reproduire

```bash
python scripts/servir.py          # annoter sur /annotation
python scripts/evaluer.py -k 8 --rapport
```
