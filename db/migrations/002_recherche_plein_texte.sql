-- Migration 002 — recherche plein texte, pour la référence S0
--
-- Pourquoi une recherche plein texte locale plutôt que celle de l'API :
-- comparer S1 (sémantique, corpus local) à la recherche de l'API ferait varier
-- deux choses à la fois — la méthode ET le corpus interrogé. Un écart de
-- performance deviendrait ininterprétable. Les deux systèmes doivent voir
-- exactement les mêmes offres pour que la comparaison ait un sens.
--
-- La configuration « french » apporte la racinisation (analyste / analystes)
-- et retire les mots vides. C'est une référence honnête, pas un homme de
-- paille : si le sémantique ne la bat pas, le résultat mérite d'être publié.

BEGIN;

ALTER TABLE offre
    ADD COLUMN IF NOT EXISTS recherche_tsv tsvector
    GENERATED ALWAYS AS (
        setweight(to_tsvector('french', coalesce(intitule, '')), 'A')
        || setweight(to_tsvector('french', coalesce(description, '')), 'B')
    ) STORED;

COMMENT ON COLUMN offre.recherche_tsv IS
    'Colonne generee : l''intitule pese plus lourd (poids A) que la description (B), '
    'car il porte l''essentiel du signal. Recalculee automatiquement a chaque mise a jour.';

CREATE INDEX IF NOT EXISTS idx_offre_tsv ON offre USING gin (recherche_tsv);

COMMIT;
