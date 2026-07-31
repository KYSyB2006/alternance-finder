-- Migration 003a — colonne vectorielle, variante pgvector
--
-- Appliquée automatiquement par scripts/initialiser.py lorsque l'extension
-- « vector » est disponible sur le serveur. C'est la variante à privilégier :
-- l'index HNSW rend la recherche des plus proches voisins sous-linéaire, là où
-- le repli 003b compare la requête à toutes les offres.

BEGIN;

CREATE EXTENSION IF NOT EXISTS vector;

ALTER TABLE offre ADD COLUMN IF NOT EXISTS vecteur vector(384);

COMMENT ON COLUMN offre.vecteur IS
    'Plongement normalise. Dimension a aligner sur le modele retenu au jalon J8.';

-- L'index n'est pas cree ici : construit sur une table vide il serait
-- inutilisable, et pgvector recommande de le batir apres chargement du corpus.
-- Le script d'indexation s'en charge une fois les vecteurs calcules.
--   CREATE INDEX idx_offre_vecteur ON offre USING hnsw (vecteur vector_cosine_ops);

COMMIT;
