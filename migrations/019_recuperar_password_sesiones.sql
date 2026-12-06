-- Lote 4: A3/RF-03 (recuperación de contraseña) y M10 (revocación de sesiones
-- al cambiar o restablecer la contraseña).
-- Aplicar en Neon ANTES de desplegar el backend del Lote 4. Es idempotente.

-- M10: marca de cuándo cambió la contraseña; los JWT emitidos antes quedan inválidos.
ALTER TABLE usuarios
    ADD COLUMN IF NOT EXISTS password_changed_at timestamp;

-- A3: enlaces de restablecimiento de un solo uso. Se guarda SOLO el hash del token
-- (sha256), nunca el token en claro.
-- Sin FOREIGN KEY a usuarios: en la base de producción (Neon) usuarios.id no tiene
-- PRIMARY KEY/UNIQUE (misma razón que en migrations/011). La limpieza al borrar
-- una cuenta la hace eliminar_usuario() en services/cuentas.py.
CREATE TABLE IF NOT EXISTS tokens_restablecimiento (
    id          serial PRIMARY KEY,
    usuario_id  integer NOT NULL,
    token_hash  varchar(64) NOT NULL,
    expira_en   timestamp NOT NULL,
    usado_en    timestamp,
    created_at  timestamp DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_tokens_restablecimiento_hash ON tokens_restablecimiento (token_hash);
CREATE INDEX IF NOT EXISTS ix_tokens_restablecimiento_usuario ON tokens_restablecimiento (usuario_id);
