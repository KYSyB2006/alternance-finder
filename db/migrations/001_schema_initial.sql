-- Migration 001 — schéma initial
-- Prérequis : PostgreSQL 14+. Aucune extension requise ici.
-- Exécution :  psql -d alternance -f db/migrations/001_schema_initial.sql
--
-- La colonne des vecteurs n'est PAS créée ici : son type dépend de la
-- disponibilité de pgvector, tranchée par la migration 003. Séparer les deux
-- permet d'installer le projet sur un PostgreSQL standard, sans extension.

BEGIN;

-- ─────────────────────────────────────────────────────────────────────────────
-- Offres normalisées. L'unicité de l'empreinte est garantie par la base et non
-- par le code applicatif : c'est le seul endroit où l'invariant tient même en
-- cas de collecte concurrente.
-- ─────────────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS offre (
    id                BIGSERIAL PRIMARY KEY,
    source_id         TEXT        NOT NULL,
    empreinte         TEXT        NOT NULL,
    intitule          TEXT        NOT NULL,
    description       TEXT,
    entreprise        TEXT,
    code_rome         TEXT,
    type_contrat      TEXT,
    commune           TEXT,
    code_postal       TEXT,
    latitude          DOUBLE PRECISION,
    longitude         DOUBLE PRECISION,
    date_publication  TIMESTAMPTZ,
    date_collecte     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_offre_empreinte UNIQUE (empreinte)
);

COMMENT ON COLUMN offre.empreinte IS
    'SHA-256 de intitule|entreprise|commune normalises (minuscules, sans accents ni ponctuation)';
CREATE INDEX IF NOT EXISTS idx_offre_rome ON offre (code_rome);
CREATE INDEX IF NOT EXISTS idx_offre_date ON offre (date_publication DESC);

-- ─────────────────────────────────────────────────────────────────────────────
-- Journal des appels : c'est la mémoire de l'agent de veille. Sans cette table,
-- aucune politique adaptative n'est possible.
-- ─────────────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS essai_collecte (
    id                BIGSERIAL PRIMARY KEY,
    horodatage        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    requete           JSONB       NOT NULL,
    nb_offres_recues  INT         NOT NULL,
    nb_offres_neuves  INT         NOT NULL,
    nb_pertinentes    INT,
    cout_appels       INT         NOT NULL DEFAULT 1
);

CREATE INDEX IF NOT EXISTS idx_essai_horodatage ON essai_collecte (horodatage DESC);
CREATE INDEX IF NOT EXISTS idx_essai_requete    ON essai_collecte USING gin (requete);

-- ─────────────────────────────────────────────────────────────────────────────
-- Vérité terrain. Ces données sont versionnées avec le code : elles sont le
-- produit d'un travail humain non reproductible automatiquement.
-- ─────────────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS annotation (
    id         BIGSERIAL PRIMARY KEY,
    requete    TEXT        NOT NULL,
    offre_id   BIGINT      NOT NULL REFERENCES offre(id) ON DELETE CASCADE,
    pertinent  BOOLEAN     NOT NULL,
    annote_le  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_annotation UNIQUE (requete, offre_id)
);

-- ─────────────────────────────────────────────────────────────────────────────
-- Sortie de l'agent de qualification. Le verdict 'a_revoir' n'est pas un échec :
-- c'est l'abstention explicite, mesurée séparément dans l'évaluation.
-- ─────────────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS qualification (
    offre_id      BIGINT PRIMARY KEY REFERENCES offre(id) ON DELETE CASCADE,
    verdict       TEXT   NOT NULL CHECK (verdict IN ('retenue', 'ecartee', 'a_revoir')),
    justification TEXT,
    criteres      JSONB,
    modele        TEXT   NOT NULL,
    evalue_le     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

COMMIT;
