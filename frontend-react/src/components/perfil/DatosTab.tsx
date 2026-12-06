"use client";

import { Camera, Trash2 } from "lucide-react";
import { useRef, useState } from "react";
import { Alert, Avatar, Button, Card, Field, Input, Modal, PasswordInput, Select, Textarea } from "@/components/ui";
import UbicacionFields from "@/components/UbicacionFields";
import RecortarFoto from "@/components/perfil/RecortarFoto";
import { apiFetch, AUTH_TOKEN_STORAGE_KEY, fileUrl, storeToken } from "@/lib/api";
import { fullName } from "@/lib/format";
import type { Usuario } from "@/lib/types";
import { useAuth } from "@/providers/AuthProvider";
import { useToast } from "@/providers/ToastProvider";

const SEXOS = ["Femenino", "Masculino", "Otro", "Prefiero no decir"];

export default function DatosTab({ user }: { user: Usuario }) {
  const { setUser, logout } = useAuth();
  const toast = useToast();
  const fileRef = useRef<HTMLInputElement>(null);
  const [form, setForm] = useState({ ...user });
  const [saving, setSaving] = useState(false);
  const [photoBusy, setPhotoBusy] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [password, setPassword] = useState("");
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [emailPassword, setEmailPassword] = useState("");
  const [pass, setPass] = useState({ actual: "", nueva: "", repetir: "" });
  const [passSaving, setPassSaving] = useState(false);
  const [passError, setPassError] = useState<string | null>(null);
  const cambiaEmail = form.email.trim().toLowerCase() !== user.email.toLowerCase();

  const set = (k: string) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) => setForm((f) => ({ ...f, [k]: e.target.value }));


  async function guardar(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setSaving(true);
    try {
      const updated = await apiFetch<Usuario>("/usuarios/me", {
        method: "PUT",
        body: {
          nombre: form.nombre,
          apellido: form.apellido,
          email: form.email,
          telefono: form.telefono || null,
          region: form.region || null,
          ciudad: form.ciudad || null,
          comuna: form.comuna || null,
          sexo: form.sexo || null,
          fecha_nacimiento: form.fecha_nacimiento || null,
          acerca_de: form.acerca_de || null,
          password_actual: cambiaEmail ? emailPassword : null,
        },
      });
      setUser(updated);
      setEmailPassword("");
      toast("Datos guardados");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSaving(false);
    }
  }

  async function cambiarPassword(e: React.FormEvent) {
    e.preventDefault();
    setPassError(null);
    if (pass.nueva !== pass.repetir) {
      setPassError("Las contraseñas nuevas no coinciden");
      return;
    }
    setPassSaving(true);
    try {
      // El backend revoca las sesiones anteriores y devuelve un token nuevo para esta.
      const res = await apiFetch<{ message: string; access_token?: string }>("/auth/password", {
        method: "PUT",
        body: { password_actual: pass.actual, password_nueva: pass.nueva },
      });
      if (res.access_token) storeToken(res.access_token, !!window.localStorage.getItem(AUTH_TOKEN_STORAGE_KEY));
      toast("Contraseña actualizada");
      setPass({ actual: "", nueva: "", repetir: "" });
    } catch (err) {
      setPassError((err as Error).message);
    } finally {
      setPassSaving(false);
    }
  }

  const [porRecortar, setPorRecortar] = useState<File | null>(null);

  function elegirFoto(file: File | undefined) {
    if (!file) return;
    if (!file.type.startsWith("image/") || file.size > 5 * 1024 * 1024) {
      toast("JPG o PNG, máx. 5 MB", "error");
      return;
    }
    setPorRecortar(file);
    if (fileRef.current) fileRef.current.value = "";
  }

  async function subirFoto(file: File | undefined) {
    if (!file) return;
    setPhotoBusy(true);
    try {
      const body = new FormData();
      body.append("imagen", file);
      const updated = await apiFetch<Usuario>("/usuarios/me/foto", { method: "POST", body });
      setUser(updated);
      toast("Foto actualizada");
    } catch (err) {
      toast((err as Error).message, "error");
    } finally {
      setPhotoBusy(false);
      if (fileRef.current) fileRef.current.value = "";
    }
  }

  async function eliminarFoto() {
    setPhotoBusy(true);
    try {
      const updated = await apiFetch<Usuario>("/usuarios/me/foto", { method: "DELETE" });
      setUser(updated);
    } catch (err) {
      toast((err as Error).message, "error");
    } finally {
      setPhotoBusy(false);
    }
  }

  async function eliminarCuenta() {
    setDeleting(true);
    try {
      await apiFetch("/usuarios/me", { method: "DELETE", body: { password } });
      logout();
      window.location.assign("/");
    } catch (err) {
      toast((err as Error).message, "error");
      setDeleting(false);
    }
  }

  return (
    <div className="grid gap-6 lg:grid-cols-[300px_1fr]">
      <Card className="h-fit p-6 text-center">
        <Avatar name={fullName(user)} src={user.tiene_foto ? fileUrl.foto(user.id, user.foto_version) : null} size={120} className="mx-auto" />
        <p className="mt-3 font-semibold text-fg">{fullName(user)}</p>
        <p className="text-sm text-fg-muted">{user.rut}</p>
        <input ref={fileRef} type="file" accept="image/*" className="hidden" onChange={(e) => elegirFoto(e.target.files?.[0])} />
        <RecortarFoto file={porRecortar} onCancel={() => setPorRecortar(null)} onConfirm={async (f) => { await subirFoto(f); setPorRecortar(null); }} />
        <div className="mt-4 flex justify-center gap-2">
          <Button size="sm" variant="outline" loading={photoBusy} onClick={() => fileRef.current?.click()}>
            <Camera className="h-4 w-4" /> Cambiar foto
          </Button>
          {user.tiene_foto && (
            <Button size="sm" variant="ghost" onClick={eliminarFoto}>
              <Trash2 className="h-4 w-4" />
            </Button>
          )}
        </div>
        <p className="mt-2 text-xs text-fg-muted">JPG o PNG, máx. 5 MB</p>
      </Card>

      <div className="space-y-6">
        <Card className="p-6 sm:p-8">
          <h2 className="font-semibold text-fg">Datos personales y de contacto</h2>
          <form onSubmit={guardar} className="mt-5 grid gap-4 sm:grid-cols-2">
            {error && <Alert className="sm:col-span-2">{error}</Alert>}
            <Field label="Nombre" required>
              {(id) => <Input id={id} required value={form.nombre} onChange={set("nombre")} />}
            </Field>
            <Field label="Apellido" required>
              {(id) => <Input id={id} required value={form.apellido} onChange={set("apellido")} />}
            </Field>
            <Field label="Correo electrónico" required>
              {(id) => <Input id={id} type="email" required value={form.email} onChange={set("email")} />}
            </Field>
            {cambiaEmail && (
              <Field label="Contraseña actual" required hint="La pedimos para confirmar el cambio de correo">
                {(id) => (
                  <PasswordInput
                    id={id}
                    required
                    value={emailPassword}
                    onChange={(e) => setEmailPassword(e.target.value)}
                    autoComplete="current-password"
                  />
                )}
              </Field>
            )}
            <Field label="Teléfono">
              {(id) => <Input id={id} type="tel" value={form.telefono} onChange={set("telefono")} placeholder="+56 9 ..." />}
            </Field>
            <UbicacionFields
              region={form.region}
              ciudad={form.ciudad}
              comuna={form.comuna}
              onChange={(patch) => setForm((f) => ({ ...f, ...patch }))}
            />
            <Field label="Sexo">
              {(id) => <Select id={id} value={form.sexo} onChange={set("sexo")} options={SEXOS} placeholder="Selecciona" />}
            </Field>
            <Field label="Fecha de nacimiento">
              {(id) => <Input id={id} type="date" value={form.fecha_nacimiento ?? ""} onChange={set("fecha_nacimiento")} />}
            </Field>
            <div className="sm:col-span-2">
              <Field label="Acerca de mí">
                {(id) => (
                  <Textarea
                    id={id}
                    value={form.acerca_de}
                    onChange={set("acerca_de")}
                    maxLength={1000}
                    placeholder="Cuéntale a las organizaciones quién eres, qué te motiva y qué experiencia tienes."
                  />
                )}
              </Field>
            </div>
            <div className="sm:col-span-2">
              <Button type="submit" loading={saving}>
                Guardar cambios
              </Button>
            </div>
          </form>
        </Card>

        <Card className="p-6 sm:p-8">
          <h2 className="font-semibold text-fg">Cambiar contraseña</h2>
          <p className="mt-1 text-sm text-fg-muted">Al cambiarla se cerrarán tus otras sesiones activas.</p>
          <form onSubmit={cambiarPassword} className="mt-5 grid gap-4 sm:grid-cols-3">
            {passError && <Alert className="sm:col-span-3">{passError}</Alert>}
            <Field label="Contraseña actual" required>
              {(id) => (
                <PasswordInput
                  id={id}
                  required
                  value={pass.actual}
                  onChange={(e) => setPass((f) => ({ ...f, actual: e.target.value }))}
                  autoComplete="current-password"
                />
              )}
            </Field>
            <Field label="Contraseña nueva" required hint="Mínimo 8 caracteres">
              {(id) => (
                <PasswordInput
                  id={id}
                  required
                  minLength={8}
                  value={pass.nueva}
                  onChange={(e) => setPass((f) => ({ ...f, nueva: e.target.value }))}
                  autoComplete="new-password"
                />
              )}
            </Field>
            <Field label="Repite la contraseña" required>
              {(id) => (
                <PasswordInput
                  id={id}
                  required
                  minLength={8}
                  value={pass.repetir}
                  onChange={(e) => setPass((f) => ({ ...f, repetir: e.target.value }))}
                  autoComplete="new-password"
                />
              )}
            </Field>
            <div className="sm:col-span-3">
              <Button type="submit" loading={passSaving}>
                Actualizar contraseña
              </Button>
            </div>
          </form>
        </Card>

        <Card className="border-red-300 after:bg-red-50 p-6 sm:p-8">
          <h2 className="font-semibold text-red-800">Zona de riesgo</h2>
          <p className="mt-1 text-sm text-fg-muted">Eliminar tu cuenta borra tu perfil, postulaciones y certificados. Esta acción no se puede deshacer.</p>
          <Button variant="danger" size="sm" className="mt-4" onClick={() => setDeleteOpen(true)}>
            Eliminar mi cuenta
          </Button>
        </Card>
      </div>

      <Modal
        open={deleteOpen}
        onClose={() => setDeleteOpen(false)}
        title="Eliminar cuenta"
        size="sm"
        footer={
          <>
            <Button variant="outline" onClick={() => setDeleteOpen(false)}>
              Cancelar
            </Button>
            <Button variant="danger" loading={deleting} disabled={!password} onClick={eliminarCuenta}>
              Eliminar definitivamente
            </Button>
          </>
        }
      >
        <Field label="Ingresa tu contraseña para confirmar" required>
          {(id) => <PasswordInput id={id} value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" />}
        </Field>
      </Modal>
    </div>
  );
}
