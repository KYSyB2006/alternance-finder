"""Table de correspondance département → chef-lieu, pour les sources qui
attendent un nom de lieu plutôt qu'un numéro de département.

Origine des données : Code officiel géographique (COG) de l'INSEE, millésime
2026 — `v_departement_2026.csv` (colonne `CHEFLIEU`, code commune du
chef-lieu) croisé avec `v_commune_2026.csv` (colonne `LIBELLE`, nom de la
commune), tous deux téléchargés depuis
`https://www.insee.fr/fr/statistiques/fichier/8740222/v_departement_2026.csv`
et `.../v_commune_2026.csv` (page de référence :
`https://www.insee.fr/fr/information/2560452`). Table construite par
croisement des deux fichiers, pas retapée de mémoire.

101 entrées : les 96 départements métropolitains (avec l'irrégularité de la
Corse, `2A`/`2B` plutôt que `20`) et les cinq départements d'outre-mer
(Guadeloupe, Martinique, Guyane, La Réunion, Mayotte — 971 à 976, en sautant
975/977/978 qui sont des collectivités d'outre-mer, pas des départements).

`91` est « Évry-Courcouronnes » et non « Évry » : les communes d'Évry et de
Courcouronnes ont fusionné en 2019 ; le COG 2026 reflète l'état actuel, pas
l'ancien chef-lieu.
"""

from __future__ import annotations

CHEFS_LIEUX: dict[str, str] = {
    "01": "Bourg-en-Bresse",
    "02": "Laon",
    "03": "Moulins",
    "04": "Digne-les-Bains",
    "05": "Gap",
    "06": "Nice",
    "07": "Privas",
    "08": "Charleville-Mézières",
    "09": "Foix",
    "10": "Troyes",
    "11": "Carcassonne",
    "12": "Rodez",
    "13": "Marseille",
    "14": "Caen",
    "15": "Aurillac",
    "16": "Angoulême",
    "17": "La Rochelle",
    "18": "Bourges",
    "19": "Tulle",
    "21": "Dijon",
    "22": "Saint-Brieuc",
    "23": "Guéret",
    "24": "Périgueux",
    "25": "Besançon",
    "26": "Valence",
    "27": "Évreux",
    "28": "Chartres",
    "29": "Quimper",
    "2A": "Ajaccio",
    "2B": "Bastia",
    "30": "Nîmes",
    "31": "Toulouse",
    "32": "Auch",
    "33": "Bordeaux",
    "34": "Montpellier",
    "35": "Rennes",
    "36": "Châteauroux",
    "37": "Tours",
    "38": "Grenoble",
    "39": "Lons-le-Saunier",
    "40": "Mont-de-Marsan",
    "41": "Blois",
    "42": "Saint-Étienne",
    "43": "Le Puy-en-Velay",
    "44": "Nantes",
    "45": "Orléans",
    "46": "Cahors",
    "47": "Agen",
    "48": "Mende",
    "49": "Angers",
    "50": "Saint-Lô",
    "51": "Châlons-en-Champagne",
    "52": "Chaumont",
    "53": "Laval",
    "54": "Nancy",
    "55": "Bar-le-Duc",
    "56": "Vannes",
    "57": "Metz",
    "58": "Nevers",
    "59": "Lille",
    "60": "Beauvais",
    "61": "Alençon",
    "62": "Arras",
    "63": "Clermont-Ferrand",
    "64": "Pau",
    "65": "Tarbes",
    "66": "Perpignan",
    "67": "Strasbourg",
    "68": "Colmar",
    "69": "Lyon",
    "70": "Vesoul",
    "71": "Mâcon",
    "72": "Le Mans",
    "73": "Chambéry",
    "74": "Annecy",
    "75": "Paris",
    "76": "Rouen",
    "77": "Melun",
    "78": "Versailles",
    "79": "Niort",
    "80": "Amiens",
    "81": "Albi",
    "82": "Montauban",
    "83": "Toulon",
    "84": "Avignon",
    "85": "La Roche-sur-Yon",
    "86": "Poitiers",
    "87": "Limoges",
    "88": "Épinal",
    "89": "Auxerre",
    "90": "Belfort",
    "91": "Évry-Courcouronnes",
    "92": "Nanterre",
    "93": "Bobigny",
    "94": "Créteil",
    "95": "Pontoise",
    "971": "Basse-Terre",
    "972": "Fort-de-France",
    "973": "Cayenne",
    "974": "Saint-Denis",
    "976": "Mamoudzou",
}


def chef_lieu(departement: str) -> str | None:
    """Renvoie le chef-lieu du département, ou `None` si le code est inconnu.

    `None` plutôt qu'une exception : un code de département mal formé ne
    doit pas faire échouer toute une collecte, seulement priver cet appel-là
    de filtre géographique — à l'appelant de décider s'il journalise.
    """
    return CHEFS_LIEUX.get(departement.strip().upper())
