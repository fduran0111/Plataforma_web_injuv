-- Código de verificación del certificado: folio público que cualquiera puede
-- consultar en /verificar para confirmar la autenticidad del documento.
ALTER TABLE postulaciones ADD COLUMN IF NOT EXISTS certificado_codigo varchar(32);
CREATE UNIQUE INDEX IF NOT EXISTS ux_postulaciones_certificado_codigo
    ON postulaciones (certificado_codigo) WHERE certificado_codigo IS NOT NULL;
