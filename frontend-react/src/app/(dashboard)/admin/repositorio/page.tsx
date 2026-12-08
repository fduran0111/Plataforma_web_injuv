"use client";

import { BookOpen, Check, Clock3, Download, FileText, GraduationCap, Plus, Search, Trash2, Upload, X } from "lucide-react";
import { useRef, useState } from "react";
import { Alert, Badge, Button, Card, ConfirmModal, EmptyState, ErrorState, Field, Input, Modal, PageHeader, Select, Spinner, Textarea } from "@/components/ui";
import { useApi } from "@/hooks/useApi";
import { apiFetch, downloadFile } from "@/lib/api";
import { CATEGORIAS_ACADEMIA, ESTADO_DOC_LABEL, ESTADO_DOC_TONE } from "@/lib/constants";
import { formatBytes, formatDate } from "@/lib/format";
import type { Documento, Tematica } from "@/lib/types";
import { useToast } from "@/providers/ToastProvider";

type Repo = { biblioteca: Documento[]; academia: Documento[]; voluntariados: {id: number; titulo: string}[] };

function DocRow({ doc, actions, review }: { doc: Documento; actions: React.ReactNode; review?: React.ReactNode }) {
  return (
    <li className="grid items-center gap-x-4 gap-y-3 px-4 py-5 sm:grid-cols-[minmax(0,1fr)_auto] sm:px-6">
      <div className="flex min-w-0 items-center gap-3">
        <div className={`shrink-0 rounded-xl p-2.5 ${doc.seccion === "biblioteca" ? "bg-ambar/20 text-[#805018]" : "bg-brand-soft text-brand"}`}>
          <FileText className="h-4 w-4" />
        </div>
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <h3 className="min-w-0 break-words font-semibold text-fg">{doc.nombre_archivo}</h3>
            {doc.seccion === "biblioteca" && doc.estado && <Badge tone={ESTADO_DOC_TONE[doc.estado]}>{ESTADO_DOC_LABEL[doc.estado]}</Badge>}
          </div>
          {doc.seccion === "academia" && <p className="break-words text-sm text-fg-secondary">{doc.oportunidad_titulo || "Sin voluntariado asignado"}</p>}
          <p className="truncate text-xs text-fg-muted">
            {[doc.organizacion_nombre || doc.autor || "INJUV", CATEGORIAS_ACADEMIA[doc.categoria ?? ""] ?? doc.tematica_nombre, formatDate(doc.fecha_edicion || doc.created_at, ""), formatBytes(doc.archivo_tamano_bytes)]
              .filter(Boolean)
              .join(" · ")}
          </p>
          {doc.descripcion && <p className="mt-0.5 line-clamp-1 text-xs text-fg-muted">{doc.descripcion}</p>}
          {doc.motivo_rechazo && <p className="mt-1 break-words text-sm text-fg-secondary">Motivo: {doc.motivo_rechazo}</p>}
        </div>
      </div>
      <div className="flex items-center gap-1 pl-12 sm:justify-end sm:pl-0">{actions}</div>
      {review && <div className="sm:col-span-2">{review}</div>}
    </li>
  );
}

export default function AdminRepositorioPage() {
  const toast = useToast();
  const { data, loading, error, reload } = useApi<Repo>("/admin/repositorio");
  const tematicas = useApi<Tematica[]>("/biblioteca/tematicas");
  const [tab, setTab] = useState<"academia" | "biblioteca">("biblioteca");
  const [q, setQ] = useState("");
  const [org, setOrg] = useState("");
  const [filtro, setFiltro] = useState("");
  const [rechazo, setRechazo] = useState<Documento | null>(null);
  const [motivo, setMotivo] = useState("");
  const [uploadOpen, setUploadOpen] = useState(false);
  const [deleting, setDeleting] = useState<Documento | null>(null);
  const [busy, setBusy] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [form, setForm] = useState({ seccion: "biblioteca", nombre_archivo: "", descripcion: "", autor: "", tematica_id: "", categoria: "guias_manuales" });
  const fileRef = useRef<HTMLInputElement>(null);
  const [actividad, setActividad] = useState("");

  const catalogo = data?.[tab] ?? [];
  const orgId = (d: Documento) => String(d.organizacion_id ?? "injuv");
  const opciones = (pares: [string, string][]) => [...new Map(pares)].sort((a,b) => a[1].localeCompare(b[1], "es")).map(([value,label]) => ({value,label}));
  const porOrg = catalogo.filter(d => !org || orgId(d) === org);
  const docs = porOrg.filter(
    (d) => (!filtro || filtro === (tab === "academia" ? String(d.oportunidad_id ?? "sin") : d.estado)) &&
      `${d.nombre_archivo} ${d.autor} ${d.organizacion_nombre ?? ""} ${d.oportunidad_titulo ?? ""}`.toLowerCase().includes(q.trim().toLowerCase()),
  );
  const pendientes = data?.biblioteca.filter((d) => d.estado === "pendiente") ?? [];
  // Academia es de solo lectura para INJUV: se agrupa por voluntariado dentro de cada organización.
  const gruposAcademia = tab === "academia"
    ? [...docs.reduce((acc, d) => {
        const key = `${orgId(d)}|${d.oportunidad_id ?? "sin"}`;
        return acc.set(key, [...(acc.get(key) ?? []), d]);
      }, new Map<string, Documento[]>())]
    : [];

  // Academia es de solo lectura para INJUV: se puede descargar, pero no borrar.
  const accionesDoc = (d: Documento) => (
    <>
      <Button size="sm" variant="secondary" className="min-h-10" aria-label={`Descargar ${d.nombre_archivo}`} onClick={() => downloadFile(`/repositorio/${d.seccion}/${d.id}/descargar`, d.nombre_archivo)}>
        <Download className="h-4 w-4" /> Descargar
      </Button>
      {d.seccion === "biblioteca" && (
        <Button size="sm" variant="ghost" title="Eliminar documento" className="min-h-10 min-w-10 text-fg-muted hover:bg-brand-red/10 hover:text-brand-red" onClick={() => setDeleting(d)} aria-label={`Eliminar ${d.nombre_archivo}`}>
          <Trash2 className="h-4 w-4" />
        </Button>
      )}
    </>
  );

  async function setEstado(d: Documento, estado: string) {
    setBusy(true);
    try {
      const body = new FormData();
      body.append("estado", estado);
      if (estado === "rechazado") body.append("motivo_rechazo", motivo.trim());
      await apiFetch(`/admin/biblioteca/${d.id}/estado`, { method: "PATCH", body });
      setRechazo(null);
      toast(estado === "aprobado" ? "Recurso aprobado" : "Recurso rechazado");
      reload();
    } catch (e) {
      toast((e as Error).message, "error");
    } finally {
      setBusy(false);
    }
  }

  async function subir(e: React.FormEvent) {
    e.preventDefault();
    const file = fileRef.current?.files?.[0];
    setFormError(null);
    if (!file) return setFormError("Adjunta el archivo");
    setBusy(true);
    try {
      const body = new FormData();
      body.append("archivo", file);
      body.append("nombre_archivo", form.nombre_archivo.trim());
      body.append("descripcion", form.descripcion.trim());
      body.append("autor", form.autor.trim());
      if (form.seccion === "biblioteca" && form.tematica_id) body.append("tematica_id", form.tematica_id);
      if (form.seccion === "academia") {
        if (!actividad) throw new Error("Selecciona un voluntariado");
        body.append("categoria", form.categoria);
        body.append("oportunidad_id", actividad);
      }
      await apiFetch(`/admin/repositorio/${form.seccion}`, { method: "POST", body });
      toast("Documento publicado");
      setUploadOpen(false);
      setForm({ ...form, nombre_archivo: "", descripcion: "", autor: "" });
      if (fileRef.current) fileRef.current.value = "";
      reload();
    } catch (err) {
      setFormError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function eliminar() {
    if (!deleting) return;
    setBusy(true);
    try {
      await apiFetch(`/admin/repositorio/${deleting.seccion}/${deleting.id}`, { method: "DELETE" });
      toast("Documento eliminado");
      setDeleting(null);
      reload();
    } catch (e) {
      toast((e as Error).message, "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <PageHeader
        title="Repositorio"
        description="Revisa los aportes para la Biblioteca pública y gestiona los materiales de aprendizaje de cada voluntariado."
        actions={
          tab === "biblioteca" ? (
            <Button onClick={() => { setForm(f => ({ ...f, seccion: "biblioteca" })); setUploadOpen(true); }}>
              <Upload className="h-4 w-4" /> Subir documento
            </Button>
          ) : undefined
        }
      />
      <div role="group" aria-label="Sección del repositorio" className="mb-6 grid gap-3 sm:grid-cols-2 sm:gap-4">
        {(["biblioteca", "academia"] as const).map(t => {
          const Icon = t === "biblioteca" ? BookOpen : GraduationCap;
          const activa = tab === t;
          return <button key={t} type="button" aria-pressed={activa}
            onClick={() => { setTab(t); setOrg(""); setFiltro(""); setQ(""); }}
            className={`group flex items-center gap-3.5 rounded-lg border-[1.5px] px-4 py-3.5 text-left transition-[background-color,border-color,color,box-shadow] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-tinta ${
              activa
                ? t === "biblioteca"
                  ? "boton-solido border-tinta bg-ambar text-tinta"
                  : "boton-solido border-tinta bg-brand text-white"
                : "border-tinta/15 bg-surface text-fg-secondary hover:border-tinta/35 hover:text-fg"
            }`}>
            <span className={`grid size-11 shrink-0 place-items-center rounded-md ${activa ? (t === "biblioteca" ? "bg-tinta/15" : "bg-white/20") : (t === "biblioteca" ? "bg-ambar/20 text-[#805018]" : "bg-brand-soft text-brand")}`}>
              <Icon className="size-5" />
            </span>
            <span className="min-w-0 flex-1">
              <span className={`block font-display text-base font-semibold leading-tight ${activa ? "" : "text-fg"}`}>{t === "biblioteca" ? "Biblioteca" : "Academia"}</span>
              <span className={`block truncate text-xs ${activa ? (t === "biblioteca" ? "text-tinta/75" : "text-white/80") : "text-fg-muted"}`}>
                {t === "biblioteca" ? "Material público con aprobación de INJUV" : "Cápsulas privadas por voluntariado"}
              </span>
            </span>
            {data && <span className={`rounded-md px-2 py-0.5 text-sm font-bold tabular-nums ${activa ? (t === "biblioteca" ? "bg-tinta/15" : "bg-white/20") : "bg-papel-strong text-fg-secondary"}`}>{data[t].length}</span>}
          </button>;
        })}
      </div>
      {error && <ErrorState message={error} onRetry={reload} />}
      {loading && !data && <Spinner />}

      <Card className="overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-2 px-4 pt-5 sm:px-6">
        <h2 className="font-display text-xl font-semibold">{tab === "biblioteca" ? "Documentos de Biblioteca" : "Materiales de Academia"}</h2>
        {tab === "biblioteca" && !!pendientes.length && <button type="button"
          onClick={() => { setQ(""); setOrg(""); setFiltro(filtro === "pendiente" ? "" : "pendiente"); }}
          aria-pressed={filtro === "pendiente"} title="Filtrar documentos en revisión"
          className="inline-flex min-h-10 items-center gap-2 rounded-md border-[1.5px] border-ambar/60 bg-ambar/20 px-3 text-sm font-semibold text-[#774910] hover:bg-ambar/35 focus-visible:outline-brand">
          <Clock3 className="size-4" /> {pendientes.length} en revisión
        </button>}
      </div>
      <div className="grid gap-2 border-b border-border px-4 py-4 sm:px-6 md:grid-cols-[1.3fr_1fr_1fr]">
      <div className="relative">
        <Search className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-fg-muted" />
        <Input aria-label="Buscar documento" placeholder="Buscar documento…" className="pl-10" value={q} onChange={(e) => setQ(e.target.value)} />
      </div>
      <Select aria-label="Organización" placeholder="Todas las organizaciones" value={org} onChange={e => { setOrg(e.target.value); setFiltro(""); }}
        options={opciones(catalogo.map(d => [orgId(d), d.organizacion_nombre || "INJUV"]))} />
      {tab === "academia"
        ? <Select aria-label="Voluntariado" placeholder="Todos los voluntariados" value={filtro} onChange={e => setFiltro(e.target.value)}
            options={opciones(porOrg.map(d => [String(d.oportunidad_id ?? "sin"), d.oportunidad_titulo || "Sin voluntariado asignado"]))} />
        : <Select aria-label="Estado" placeholder="Todos los estados" value={filtro} onChange={e => setFiltro(e.target.value)}
            options={Object.entries(ESTADO_DOC_LABEL).map(([value,label]) => ({value,label}))} />}
      </div>
      {tab === "academia" && (
        <p className="px-4 pt-3 text-sm text-fg-muted sm:px-6">
          Solo lectura: cada organización administra el material de sus voluntariados.
        </p>
      )}
      {data && !docs.length && <EmptyState icon={FileText} title="Sin documentos" />}
      {!!docs.length && (
      <ul className="divide-y divide-tinta/[0.07]">
        {tab === "academia" && gruposAcademia.map(([key, grupo]) => (
          <li key={key}>
            <p className="bg-papel-strong px-4 py-2 text-xs font-semibold uppercase tracking-wide text-fg-secondary sm:px-6">
              {grupo[0].oportunidad_titulo || "Sin voluntariado asignado"} — {grupo[0].organizacion_nombre || "INJUV"}
            </p>
            <ul className="divide-y divide-tinta/[0.07]">
              {grupo.map((d) => <DocRow key={d.id} doc={d} actions={accionesDoc(d)} />)}
            </ul>
          </li>
        ))}
        {tab === "biblioteca" && docs.map((d) => (
          <DocRow
            key={d.id}
            doc={d}
            review={d.seccion === "biblioteca" && d.estado === "pendiente" && (
                  <div className="flex w-full flex-wrap items-center gap-x-4 gap-y-2 rounded-md border-[1.5px] border-dashed border-ambar/60 bg-ambar/10 px-3.5 py-2.5">
                    <span className="inline-flex items-center gap-2 text-sm font-semibold text-[#7a4d0e]">
                      <Clock3 className="size-4" /> Decidir publicación
                    </span>
                    <span className="flex flex-wrap gap-2 sm:ml-auto">
                      <Button size="sm" variant="success" className="min-h-10 px-5" loading={busy} onClick={() => setEstado(d, "aprobado")}>
                        <Check className="h-4 w-4" /> Aprobar
                      </Button>
                      <Button size="sm" variant="danger-soft" className="min-h-10 px-5" disabled={busy} onClick={() => { setRechazo(d); setMotivo(""); }}>
                        <X className="h-4 w-4" /> Rechazar
                      </Button>
                    </span>
                  </div>
                )}
            actions={accionesDoc(d)}
          />
        ))}
      </ul>
      )}
      </Card>

      <Modal open={!!rechazo} title="Rechazar documento" onClose={() => !busy && setRechazo(null)}
        footer={<><Button variant="outline" disabled={busy} onClick={() => setRechazo(null)}>Cancelar</Button>
          <Button variant="danger" loading={busy} disabled={!motivo.trim()} onClick={() => rechazo && setEstado(rechazo, "rechazado")}>Confirmar rechazo</Button></>}>
        <p className="mb-4 break-words font-semibold">{rechazo?.nombre_archivo}</p>
        <Field label="Motivo del rechazo" required hint="La organización verá este motivo en sus materiales enviados.">
          {id => <Textarea id={id} required maxLength={500} value={motivo} onChange={e => setMotivo(e.target.value)} />}
        </Field>
      </Modal>

      <Modal
        open={uploadOpen}
        onClose={() => setUploadOpen(false)}
        title="Subir documento"
        footer={
          <>
            <Button variant="outline" onClick={() => setUploadOpen(false)}>
              Cancelar
            </Button>
            <Button loading={busy} onClick={subir}>
              <Plus className="h-4 w-4" /> {form.seccion === "biblioteca" ? "Enviar a revisión" : "Publicar"}
            </Button>
          </>
        }
      >
        <form onSubmit={subir} className="space-y-4">
          {formError && <Alert>{formError}</Alert>}
          <Field label="Sección" required>
            {(id) => (
              <Select
                id={id}
                value={form.seccion}
                onChange={(e) => setForm((f) => ({ ...f, seccion: e.target.value }))}
                options={[
                  { value: "biblioteca", label: "Biblioteca (investigaciones y estudios)" },
                ]}
              />
            )}
          </Field>
          <Field label="Título" hint="Si lo dejas vacío se usa el nombre del archivo">
            {(id) => <Input id={id} maxLength={255} value={form.nombre_archivo} onChange={(e) => setForm((f) => ({ ...f, nombre_archivo: e.target.value }))} />}
          </Field>
          {form.seccion === "academia" && <Field label="Voluntariado" required>
            {id => <Select id={id} value={actividad} placeholder="Selecciona una actividad" onChange={e => setActividad(e.target.value)} options={(data?.voluntariados ?? []).map(op => ({value: op.id, label: op.titulo}))} />}
          </Field>}
          <Field label="Descripción" required={form.seccion === "academia"}>
            {(id) => <Textarea id={id} maxLength={500} value={form.descripcion} onChange={(e) => setForm((f) => ({ ...f, descripcion: e.target.value }))} />}
          </Field>
          <Field label="Autor">
            {(id) => <Input id={id} maxLength={150} placeholder="INJUV" value={form.autor} onChange={(e) => setForm((f) => ({ ...f, autor: e.target.value }))} />}
          </Field>
          {form.seccion === "biblioteca" ? (
            <Field label="Temática">
              {(id) => (
                <Select
                  id={id}
                  value={form.tematica_id}
                  onChange={(e) => setForm((f) => ({ ...f, tematica_id: e.target.value }))}
                  options={(tematicas.data ?? []).map((t) => ({ value: t.id, label: t.nombre }))}
                  placeholder="Sin temática"
                />
              )}
            </Field>
          ) : (
            <Field label="Categoría" required>
              {(id) => (
                <Select
                  id={id}
                  value={form.categoria}
                  onChange={(e) => setForm((f) => ({ ...f, categoria: e.target.value }))}
                  options={Object.entries(CATEGORIAS_ACADEMIA).map(([value, label]) => ({ value, label }))}
                />
              )}
            </Field>
          )}
          <Field label="Archivo" required hint={form.seccion === "academia" ? "PDF, imágenes o videos (máx. 500 MB)" : "Documentos (máx. 50 MB)"}>
            {() => <input ref={fileRef} type="file" className="block w-full text-sm file:mr-4 file:rounded-lg file:border-0 file:bg-brand-soft file:px-4 file:py-2 file:font-semibold file:text-brand" />}
          </Field>
        </form>
      </Modal>

      <ConfirmModal
        open={!!deleting}
        onClose={() => setDeleting(null)}
        onConfirm={eliminar}
        loading={busy}
        danger
        title="Eliminar documento"
        confirmLabel="Eliminar"
        message={<>Vas a eliminar <strong>{deleting?.nombre_archivo}</strong>.</>}
      />
    </>
  );
}
