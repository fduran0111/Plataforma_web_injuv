"use client";

import Link from "next/link";
import { useState } from "react";
import { Alert, Button, Field, Input } from "@/components/ui";
import { apiFetch } from "@/lib/api";

export default function RecuperarPage() {
  const [email, setEmail] = useState("");
  const [enviado, setEnviado] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await apiFetch("/auth/recuperar", { method: "POST", body: { email: email.trim() } });
      setEnviado(true);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <>
      <h1 className="font-display text-[clamp(2.6rem,1.6rem+3.4vw,4.25rem)] leading-[0.95] tracking-[-0.03em] text-fg">
        <span className="linea">
          <span>Recupera tu</span>
        </span>
        <span className="linea">
          <span>contraseña</span>
        </span>
      </h1>
      <p className="hero-sigue mt-4 text-fg-secondary">Te enviaremos un enlace a tu correo para crear una contraseña nueva.</p>
      {enviado ? (
        <div className="hero-sigue mt-10 space-y-5">
          <Alert tone="green">
            Si el correo está registrado, te enviamos un enlace para restablecer tu contraseña. Revisa tu bandeja y el spam: el enlace vence en 30 minutos.
          </Alert>
          <Link href="/login" className="block text-center text-sm font-semibold text-brand underline-offset-4 hover:underline">
            Volver a iniciar sesión
          </Link>
        </div>
      ) : (
        <form onSubmit={onSubmit} className="hero-sigue mt-10 space-y-5">
          {error && <Alert>{error}</Alert>}
          <Field label="Correo electrónico" required>
            {(id) => (
              <Input id={id} type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} placeholder="tu@correo.cl" />
            )}
          </Field>
          <Button type="submit" size="lg" className="w-full" loading={submitting}>
            Enviar enlace
          </Button>
        </form>
      )}
      {!enviado && (
        <p className="hero-sigue mt-6 text-center text-sm text-fg-muted">
          ¿La recordaste?{" "}
          <Link href="/login" className="font-semibold text-brand underline-offset-4 hover:underline">
            Inicia sesión
          </Link>
        </p>
      )}
    </>
  );
}
