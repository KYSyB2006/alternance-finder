-- Migration 003b — colonne vectorielle, repli sans pgvector
--
-- Appliquée lorsque l'extension « vector » n'est pas disponible. Sous Windows,
-- pgvector doit être compilé avec les outils Microsoft Visual C++, ce qui
-- représente plusieurs gigaoctets d'outillage pour une extension de quelques
-- centaines de kilooctets. Ce repli évite cette dépendance.
--
-- Le vecteur est stocké en tableau de flottants natif. Les vecteurs étant
-- normalisés à la norme 1 en amont, la similarité cosinus se réduit au produit
-- scalaire, que PostgreSQL calcule avec `unnest` à deux arguments :
--
--   SELECT SUM(a * b) FROM unnest(vecteur, $1::float8[]) AS t(a, b)
--
-- Ce que ce repli coûte : la comparaison est exhaustive, sans index. Le temps
-- de réponse croît linéairement avec le corpus, là où l'index HNSW de pgvector
-- reste sous-linéaire. À quelques milliers d'offres la différence est
-- imperceptible ; au-delà de quelques dizaines de milliers, elle se voit.

BEGIN;

ALTER TABLE offre ADD COLUMN IF NOT EXISTS vecteur DOUBLE PRECISION[];

COMMENT ON COLUMN offre.vecteur IS
    'Plongement normalise, stocke en tableau natif faute de pgvector. '
    'Similarite = produit scalaire, calcule par unnest a deux arguments.';

-- Garde-fou : une dimension incoherente passerait inapercue avec un tableau,
-- alors que le type vector(384) l'aurait rejetee. On retablit la verification.
ALTER TABLE offre DROP CONSTRAINT IF EXISTS ck_offre_vecteur_dimension;
ALTER TABLE offre ADD CONSTRAINT ck_offre_vecteur_dimension
    CHECK (vecteur IS NULL OR array_length(vecteur, 1) = 384);

COMMIT;
