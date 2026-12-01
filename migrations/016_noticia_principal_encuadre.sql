BEGIN;
ALTER TABLE noticias
    ADD COLUMN IF NOT EXISTS principal boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS foco_x integer CHECK (foco_x BETWEEN 0 AND 100),
    ADD COLUMN IF NOT EXISTS foco_y integer CHECK (foco_y BETWEEN 0 AND 100);
CREATE UNIQUE INDEX IF NOT EXISTS noticias_una_principal ON noticias (principal) WHERE principal;
COMMIT;
