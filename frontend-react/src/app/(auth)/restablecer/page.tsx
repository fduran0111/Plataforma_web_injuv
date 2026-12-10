"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { Alert, Button, Field, PasswordInput } from "@/components/ui";
import { apiFetch } from "@/lib/api";

function RestablecerForm() {
  const token = useSearchParams().get("token") ?? "";
  const [pass, setPass] = useState({ nueva: "", repetir: "" });
  const [error, setError] = useState<string | null>(null);
  const [hecho, setHecho] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    if (pass.nueva !== pass.repetir) {
      setError("Las contraseñas nuevas no coinciden");
      return;
    }
    setSubmitting(true);
    try {
      await apiFetch("/auth/restablecer", { method: "POST", body: { token, password_nueva: pass.nueva } });
      setHecho(true);
    } catch (err) {
      setError((err as Error).message);
      setSubmitting(false);
    }
  }

  if (hecho) {
    return (
      <div className="hero-sigue mt-10 space-y-5">
        <Alert tone="green">Contraseña actualizada. Tus otras sesiones se cerraron: inicia sesión con la contraseña nueva.</Alert>
        <Link href="/login" className="block text-center text-sm font-semibold text-brand underline-offset-4 hover:underline">
          Ir a iniciar sesión
        </Link>
      </div>
    );
  }

  if (!token) {
    return (
      <div className="hero-sigue mt-10 space-y-5">
        <Alert>El enlace no es válido. Pide uno nuevo para restablecer tu contraseña.</Alert>
        <Link href="/recuperar" className="block text-center text-sm font-semibold text-brand underline-offset-4 hover:underline">
          Recuperar contraseña
        </Link>
      </div>
    );
  }

  return (
    <form onSubmit={onSubmit} className="hero-sigue mt-10 space-y-5">
      {error && <Alert>{error}</Alert>}
      <Field label="Contraseña nueva" required hint="Mínimo 8 caracteres">
        {(id) => (
          <PasswordInput
            id={id}
            autoComplete="new-password"
            required
            minLength={8}
            value={pass.nueva}
            onChange={(e) => setPass((f) => ({ ...f, nueva: e.target.value }))}
          />
        )}
      </Field>
      <Field label="Repite la contraseña" required>
        {(id) => (
          <PasswordInput
            id={id}
            autoComplete="new-password"
            required
            minLength={8}
            value={pass.repetir}
            onChange={(e) => setPass((f) => ({ ...f, repetir: e.target.value }))}
          />
        )}
      </Field>
      <Button type="submit" size="lg" className="w-full" loading={submitting}>
        Guardar contraseña
      </Button>
    </form>
  );
}

export default function RestablecerPage() {
  return (
    <>
      <h1 className="font-display text-[clamp(2.6rem,1.6rem+3.4vw,4.25rem)] leading-[0.95] tracking-[-0.03em] text-fg">
        <span className="linea">
          <span>Contraseña</span>
        </span>
        <span className="linea">
          <span>nueva</span>
        </span>
      </h1>
      <p className="hero-sigue mt-4 text-fg-secondary">Elige una contraseña nueva para tu cuenta.</p>
      <Suspense>
        <RestablecerForm />
      </Suspense>
    </>
  );
}
