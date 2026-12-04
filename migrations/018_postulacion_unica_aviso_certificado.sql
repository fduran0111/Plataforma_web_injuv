-- Lote 1: A6 (postulación única por voluntario) y C2 (aviso único de certificado no emitido).
--
-- ANTES DE APLICAR: verificar que no existan duplicados o el CREATE UNIQUE INDEX fallará.
--   SELECT usuario_id, oportunidad_id, COUNT(*)
--   FROM postulaciones
--   GROUP BY usuario_id, oportunidad_id
--   HAVING COUNT(*) > 1;

-- A6: una sola postulación por voluntario por voluntariado.
CREATE UNIQUE INDEX IF NOT EXISTS ux_postulaciones_usuario_oportunidad
    ON postulaciones (usuario_id, oportunidad_id);

-- C2: marca de "ya se avisó al equipo" para no repetir la notificación cuando el
-- certificado automático no se emite por asistencia incompleta o por falta de listas.
ALTER TABLE postulaciones
    ADD COLUMN IF NOT EXISTS aviso_certificado_asistencia timestamp;
