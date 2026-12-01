"use client";

import { Newspaper, Pencil, Plus, Trash2 } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import FotoNoticia from "@/components/FotoNoticia";
import { Alert, Badge, Button, Card, ConfirmModal, EmptyState, ErrorState, Field, Input, Modal, PageHeader, Select, Spinner, Textarea } from "@/components/ui";
import FilasAnimadas from "@/components/admin/FilasAnimadas";
import { useApi } from "@/hooks/useApi";
import { apiFetch, fileUrl } from "@/lib/api";
import { formatDate } from "@/lib/format";
import type { Noticia } from "@/lib/types";
import { useToast } from "@/providers/ToastProvider";

const ESTADOS = [
  { value: "activa", label: "Publicada" },
  { value: "borrador", label: "Borrador" },
  { value: "inactiva", label: "Oculta" },
];
const TONE = { activa: "green" as const, borrador: "amber" as const, inactiva: "slate" as const };

type FormState = { titulo: string; resumen: string; contenido: string; estado: string; quitar_imagen: boolean; principal: boolean; recortar: boolean; x: number; y: number };

const EMPTY: FormState = { titulo: "", resumen: "", contenido: "", estado: "activa", quitar_imagen: false, principal: false, recortar: true, x: 50, y: 50 };

export default function AdminNoticiasPage() {
  const toast = useToast();
  const { data, loading, error, reload } = useApi<Noticia[]>("/noticias/admin");
  const [editing, setEditing] = useState<Noticia | null>(null);
  const [form, setForm] = useState<FormState | null>(null);
  const [deleting, setDeleting] = useState<Noticia | null>(null);
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const [local, setLocal] = useState("");
  useEffect(() => () => { if (local) URL.revokeObjectURL(local); }, [local]);
  const foto = local || (editing?.imagen && !form?.quitar_imagen ? fileUrl.noticia(editing.imagen) : "");
  function cerrar() {
    setForm(null);
    setLocal("");
  }

  const open = (n: Noticia | null) => {
    setEditing(n);
    setLocal("");
    setForm(n ? { ...EMPTY, titulo: n.titulo, resumen: n.resumen, contenido: n.contenido, estado: n.estado, principal: !!n.principal, recortar: n.foco_x != null || n.foco_y != null, x: n.foco_x ?? 50, y: n.foco_y ?? 50 } : EMPTY);
    setFormError(null);
  };

  async function guardar(file: File | undefined) {
    if (!form) return;
    setFormError(null);
    setSaving(true);
    try {
      const body = new FormData();
      body.append("titulo", form.titulo.trim());
      body.append("contenido", form.contenido.trim());
      body.append("resumen", form.resumen.trim());
      body.append("estado", form.estado);
      if (!editing || form.principal !== !!editing.principal) body.append("principal", String(form.principal));
      if (foto && form.recortar) {
        body.append("foco_x", String(form.x));
        body.append("foco_y", String(form.y));
      } else {
        body.append("foto_completa", "true");
      }
      if (file) body.append("imagen", file);
      if (editing) {
        body.append("quitar_imagen", String(form.quitar_imagen && !file));
        await apiFetch(`/noticias/${editing.id}`, { method: "PUT", body });
      } else {
        await apiFetch("/noticias", { method: "POST", body });
      }
      toast(editing ? "Noticia actualizada" : "Noticia publicada");
      cerrar();
      reload();
    } catch (e) {
      setFormError((e as Error).message);
    } finally {
      setSaving(false);
    }
  }

  async function eliminar() {
    if (!deleting) return;
    setSaving(true);
    try {
      await apiFetch(`/noticias/${deleting.id}`, { method: "DELETE" });
      toast("Noticia eliminada");
      setDeleting(null);
      reload();
    } catch (e) {
      toast((e as Error).message, "error");
    } finally {
      setSaving(false);
    }
  }

  return (
    <>
      <PageHeader
        title="Noticias"
        description="Publica novedades visibles en la página de inicio y en /noticias."
        actions={
          <Button onClick={() => open(null)}>
            <Plus className="h-4 w-4" /> Nueva noticia
          </Button>
        }
      />
      {error && <ErrorState message={error} onRetry={reload} />}
      {loading && !data && <Spinner />}
      {data?.length === 0 && <EmptyState icon={Newspaper} title="Aún no hay noticias" />}
      {!!data?.length && (
      <Card className="overflow-hidden">
      <FilasAnimadas>
        {data.map((n) => (
          <li key={n.id} className="flex items-center gap-4 px-5 py-4 transition-colors hover:bg-tinta/[0.025]">
            {n.imagen && (
              // eslint-disable-next-line @next/next/no-img-element
              <img src={fileUrl.noticia(n.imagen)} alt="" style={{objectPosition: `${n.foco_x ?? 50}% ${n.foco_y ?? 50}%`}} className="h-14 w-20 shrink-0 rounded-lg object-cover" />
            )}
            <div className="min-w-0 flex-1">
              <Link href={`/noticias/${n.id}`} className="font-semibold text-fg hover:text-brand">
                {n.titulo}
              </Link>
              <p className="truncate text-xs text-fg-muted">
                {n.principal && <strong className="text-brand">Principal · </strong>}
                {formatDate(n.fecha_publicacion)} · por {n.autor_nombre}
              </p>
            </div>
            <Badge tone={TONE[n.estado]}>{ESTADOS.find((e) => e.value === n.estado)?.label}</Badge>
            <Button size="sm" variant="outline" onClick={() => open(n)} aria-label={`Editar ${n.titulo}`}>
              <Pencil className="h-4 w-4" />
            </Button>
            <Button size="sm" variant="ghost" className="text-red-600" onClick={() => setDeleting(n)} aria-label={`Eliminar ${n.titulo}`}>
              <Trash2 className="h-4 w-4" />
            </Button>
          </li>
        ))}
      </FilasAnimadas>
      </Card>
      )}

      <Modal
        open={!!form}
        onClose={cerrar}
        title={editing ? "Editar noticia" : "Nueva noticia"}
        size="lg"
        footer={
          <>
            <Button variant="outline" onClick={cerrar}>
              Cancelar
            </Button>
            <Button loading={saving} disabled={!form || form.titulo.trim().length < 3 || form.contenido.trim().length < 10} onClick={() => guardar(fileRef.current?.files?.[0])}>
              {editing ? "Guardar cambios" : "Publicar"}
            </Button>
          </>
        }
      >
        <div className="space-y-4">
          {formError && <Alert>{formError}</Alert>}
          <Field label="Título" required>
            {(id) => <Input id={id} maxLength={200} value={form?.titulo ?? ""} onChange={(e) => setForm((f) => f && { ...f, titulo: e.target.value })} />}
          </Field>
          <Field label="Resumen" hint="Se muestra en las tarjetas del listado">
            {(id) => <Textarea id={id} maxLength={500} className="min-h-20" value={form?.resumen ?? ""} onChange={(e) => setForm((f) => f && { ...f, resumen: e.target.value })} />}
          </Field>
          <Field label="Contenido" required>
            {(id) => <Textarea id={id} className="min-h-44" value={form?.contenido ?? ""} onChange={(e) => setForm((f) => f && { ...f, contenido: e.target.value })} />}
          </Field>
          <Field label="Estado">
            {(id) => <Select id={id} value={form?.estado} onChange={(e) => setForm((f) => f && { ...f, estado: e.target.value, principal: e.target.value === "activa" && f.principal })} options={ESTADOS} />}
          </Field>
          {form?.estado === "activa" && <label className="flex items-start gap-3 text-sm">
            <input type="checkbox" checked={form.principal} className="mt-1 accent-brand" onChange={e => setForm(f => f && {...f, principal: e.target.checked})} />
            <span><strong>Elegir como noticia principal</strong><span className="block text-fg-muted">Reemplaza a la principal actual. Sin una elección, se muestra la más reciente.</span></span>
          </label>}
          <Field label="Imagen de portada" hint="JPG, PNG, WebP o GIF · Máximo 5 MB">
            {(id) => <input id={id} ref={fileRef} type="file" accept=".jpg,.jpeg,.png,.webp,.gif" className="block w-full text-sm file:mr-4 file:rounded-lg file:border-0 file:bg-brand-soft file:px-4 file:py-2 file:font-semibold file:text-brand" onChange={e => {
              const file = e.target.files?.[0];
              if (file && (file.size > 5 * 1024 * 1024 || !/\.(jpe?g|png|webp|gif)$/i.test(file.name))) {
                e.target.value = "";
                setLocal("");
                setFormError("Elige una imagen compatible de hasta 5 MB.");
                return;
              }
              setFormError(null);
              setLocal(file ? URL.createObjectURL(file) : "");
              if (file) setForm(f => f && {...f, quitar_imagen: false, recortar: true, x: 50, y: 50});
            }} />}
          </Field>
          {foto && form && (
            <fieldset className="space-y-3 rounded-xl border border-border p-4">
              <legend className="px-1 text-sm font-semibold">Vista previa y encuadre</legend>
              <div className="grid grid-cols-[1.6fr_1fr] items-end gap-3">
                {(["Portada", "Tarjeta"] as const).map((nombre, i) => <figure key={nombre}>
                  <div className={`relative overflow-hidden rounded-lg bg-papel-strong ${i ? "aspect-[4/3]" : "aspect-[16/10]"}`}>
                    <FotoNoticia src={foto} x={form.recortar ? form.x : null} y={form.recortar ? form.y : null} alt={`Vista previa: ${nombre}`} />
                  </div><figcaption className="mt-1 text-xs text-fg-muted">{nombre}</figcaption>
                </figure>)}
              </div>
              <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={form.recortar} onChange={e => setForm(f => f && {...f, recortar: e.target.checked})} />Llenar el marco con la foto</label>
              {form.recortar && <div className="grid gap-3 sm:grid-cols-2">
                {(["x", "y"] as const).map(eje => <label key={eje} className="text-sm">
                  {eje === "x" ? "Horizontal" : "Vertical"} <span className="text-fg-muted tabular-nums">{form[eje]}%</span>
                  <input className="block h-8 w-full accent-brand" type="range" min="0" max="100" value={form[eje]} onChange={e => setForm(f => f && {...f, [eje]: Number(e.target.value)})} />
                </label>)}
              </div>}
              <Button size="sm" variant="ghost" className="text-red-600" onClick={() => {
                if (fileRef.current) fileRef.current.value = "";
                setLocal("");
                setForm(f => f && {...f, quitar_imagen: true});
              }}>
                Quitar imagen
              </Button>
            </fieldset>
          )}
          {editing?.imagen && form?.quitar_imagen && <Alert tone="amber">La imagen actual se eliminará al guardar.</Alert>}
        </div>
      </Modal>

      <ConfirmModal
        open={!!deleting}
        onClose={() => setDeleting(null)}
        onConfirm={eliminar}
        loading={saving}
        danger
        title="Eliminar noticia"
        confirmLabel="Eliminar"
        message={<>Vas a eliminar <strong>{deleting?.titulo}</strong>.</>}
      />
    </>
  );
}
