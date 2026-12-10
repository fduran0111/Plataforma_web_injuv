ALTER TABLE biblioteca_documentos
    ADD COLUMN IF NOT EXISTS motivo_rechazo varchar(500);
git