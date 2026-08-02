-- ─────────────────────────────────────────────────────────────────────────────
-- URL de candidature directe.
--
-- Sans elle, l'interface montrait des offres sur lesquelles rien n'était
-- possible : le survol des cartes promettait une interaction (translation,
-- ombre) que le clic ne tenait pas. Cette colonne est ce qui permet de tenir
-- cette promesse quand la source en fournit une, et de s'abstenir sinon.
--
-- Nullable, sans valeur par défaut : une offre sans lien connu ne doit pas se
-- voir attribuer une URL inventée. Les offres déjà en base avant cette
-- migration restent à NULL jusqu'à leur prochaine collecte — pas de tentative
-- de reconstruire un lien après coup à partir de champs qui ne le portent
-- pas.
-- ─────────────────────────────────────────────────────────────────────────────

BEGIN;

ALTER TABLE offre
    ADD COLUMN IF NOT EXISTS url TEXT;

COMMENT ON COLUMN offre.url IS
    'URL de candidature directe si la source en fournit une (voir chaque '
    'adaptateur : contact.urlPostulation/origineOffre.urlOrigine pour France '
    'Travail, apply.url pour La Bonne Alternance, redirect_url pour Adzuna). '
    'NULL si absente en amont — jamais reconstruite.';

COMMIT;
