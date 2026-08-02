-- ─────────────────────────────────────────────────────────────────────────────
-- Provenance des offres : de quelle plateforme vient chacune.
--
-- Le cahier des charges limitait la v1 à une seule source. La restriction est
-- levée pour La Bonne Alternance et Adzuna, seules plateformes disposant d'une
-- API publique en libre-service — Indeed a retiré la sienne en 2024, LinkedIn
-- réserve la sienne à ses partenaires.
--
-- Pourquoi une colonne plutôt qu'un préfixe dans source_id
-- ────────────────────────────────────────────────────────
-- Les identifiants de deux plateformes vivent dans des espaces de noms
-- distincts et peuvent coïncider. Les concaténer produirait une clé lisible par
-- personne et impossible à interroger : compter les offres par plateforme
-- exigerait un LIKE sur un préfixe, ce qu'aucun index ne sert.
--
-- Ce que cette colonne dit, et ce qu'elle ne dit pas
-- ─────────────────────────────────────────────────
-- Elle enregistre la plateforme où l'offre a été vue **en premier**, pas
-- toutes celles qui la diffusent. L'empreinte de déduplication porte sur
-- (intitulé, entreprise, commune) : une même offre publiée sur deux
-- plateformes n'entre qu'une fois, et le ON CONFLICT DO NOTHING conserve la
-- première arrivée.
--
-- C'est un choix, pas un oubli. Suivre toutes les diffusions demanderait une
-- table de liaison, pour une information dont on ne sait pas quoi faire :
-- postuler deux fois à la même offre n'a pas d'intérêt. En revanche, savoir
-- quelle plateforme rapporte le plus d'offres inédites permet d'y consacrer
-- le quota — et c'est exactement ce que l'agent de veille exploite.
-- ─────────────────────────────────────────────────────────────────────────────

BEGIN;

ALTER TABLE offre
    ADD COLUMN IF NOT EXISTS source TEXT NOT NULL DEFAULT 'france_travail';

COMMENT ON COLUMN offre.source IS
    'Plateforme ou l''offre a ete vue en premier. Le defaut vaut pour les '
    'offres collectees avant l''ouverture aux sources multiples.';

-- Index sur la provenance : les requetes de bilan groupent par source, et un
-- parcours sequentiel sur plusieurs dizaines de milliers d'offres pour compter
-- trois valeurs distinctes serait disproportionne.
CREATE INDEX IF NOT EXISTS idx_offre_source ON offre (source);

-- La provenance entre aussi dans le journal des essais : sans elle, deux
-- plateformes interrogees avec les memes mots-cles produiraient des lignes
-- indiscernables, et le rendement mesure par l'agent melangerait les deux.
ALTER TABLE essai_collecte
    ADD COLUMN IF NOT EXISTS source TEXT NOT NULL DEFAULT 'france_travail';

COMMIT;
