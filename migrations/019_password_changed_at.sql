-- 019: invalidar sesiones emitidas antes del último cambio de contraseña (M10).
-- Se guarda la fecha del cambio; los tokens JWT con iat anterior quedan rechazados.
ALTER TABLE usuarios ADD COLUMN IF NOT EXISTS password_changed_at TIMESTAMP;
