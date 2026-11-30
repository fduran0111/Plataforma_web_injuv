BEGIN;

-- Los documentos de Biblioteca ya publicados conservan su visibilidad.
ALTER TABLE biblioteca_documentos ADD COLUMN IF NOT EXISTS estado varchar(20) NOT NULL DEFAULT 'aprobado';
ALTER TABLE biblioteca_documentos ALTER COLUMN estado SET DEFAULT 'pendiente';

-- Los materiales antiguos quedan sin asignar y no son visibles para participantes.
ALTER TABLE academia_documentos ADD COLUMN IF NOT EXISTS oportunidad_id integer
    REFERENCES oportunidades(id) ON DELETE SET NULL;
CREATE INDEX IF NOT EXISTS academia_por_oportunidad ON academia_documentos(oportunidad_id);

COMMIT;
