"use client";

import { Building2, Download, ExternalLink, Search, Trash2 } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { Avatar, Badge, Button, Card, ConfirmModal, EmptyState, ErrorState, Input, PageHeader, Select, Spinner, Stars, Textarea } from "@/components/ui";
import FilasAnimadas from "@/components/admin/FilasAnimadas";
import { useApi } from "@/hooks/useApi";
import { apiFetch, downloadFile, fileUrl } from "@/lib/api";
import { REGIONES } from "@/lib/constants";
import { formatRut } from "@/lib/format";
import type { Organizacion } from "@/lib/types";
import { useToast } from "@/providers/ToastProvider";

export default function AdminOrganizacionesPage() {
  const toast = useToast();
  const { data, loading, error, reload } = useApi<Organizacion[]>("/admin/organizaciones");
  const [q, setQ] = useState("");
  const [deleting, setDeleting] = useState<Organizacion | null>(null);
  const [motivo, setMotivo] = useState("");
  const [busy, setBusy] = useState(false);

  const [region, setRegion] = useState("");
  const [descargando, setDescargando] = useState(false);

  const lista = (data ?? []).filter(
    (o) =>
      (!region || o.region === region) &&
      (!q.trim() || `${o.nombre} ${o.admin_nombre ?? ""} ${o.rut ?? ""}`.toLowerCase().includes(q.trim().toLowerCase())),
  );

  async function descargar() {
    setDescargando(true);
    try {
      await downloadFile(`/admin/organizaciones/exportar${region ? `?region=${encodeURIComponent(region)}` : ""}`, "organizaciones_injuv.xlsx");
    } catch {
      toast("No se pudo descargar el Excel. Inténtalo de nuevo.", "error");
    } finally {
      setDescargando(false);
    }
  }

  async function eliminar() {
    if (!deleting) return;
    if (!motivo.trim()) {
      toast("Indica el motivo de la eliminación; se enviará por correo al administrador de la organización.", "error");
      return;
    }
    setBusy(true);
    try {
      await apiFetch(`/admin/organizaciones/${deleting.id}?motivo=${encodeURIComponent(motivo.trim())}`, { method: "DELETE" });
      toast("Organización eliminada; se avisó a su administrador");
      setDeleting(null);
      setMotivo("");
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
        title="Organizaciones"
        description={`${data?.length ?? 0} organizaciones registradas.`}
        actions={
          <Button variant="outline" loading={descargando} onClick={descargar}>
            <Download aria-hidden className="h-4 w-4" /> {region ? "Descargar Excel de la región" : "Descargar Excel"}
          </Button>
        }
      />
      <div className="mb-6 flex flex-wrap gap-3">
        <div className="relative w-full max-w-md">
          <Search className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-fg-muted" />
          <Input placeholder="Buscar por nombre, admin o RUT…" className="pl-10" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
        <Select
          aria-label="Región"
          className="w-full sm:w-64"
          value={region}
          onChange={(e) => setRegion(e.target.value)}
          options={REGIONES as unknown as string[]}
          placeholder="Todas las regiones"
        />
      </div>
      {error && <ErrorState message={error} onRetry={reload} />}
      {loading && !data && <Spinner />}
      {data && !lista.length && <EmptyState icon={Building2} title="Sin resultados" />}
      {!!lista.length && (
      <Card className="overflow-hidden">
      <FilasAnimadas>
        {lista.map((o) => (
          <li key={o.id} className="flex flex-wrap items-center justify-between gap-4 px-5 py-4 transition-colors hover:bg-tinta/[0.025]">
            <div className="flex min-w-0 items-center gap-3">
              <Avatar name={o.nombre} src={o.tiene_logo ? fileUrl.logo(o.id, o.logo_version) : null} size={44} />
              <div className="min-w-0">
                <Link href={`/organizaciones/${o.id}`} className="flex items-center gap-1.5 font-semibold text-fg hover:text-brand">
                  <span className="truncate">{o.nombre}</span>
                  <ExternalLink className="h-3.5 w-3.5 shrink-0" />
                </Link>
                <p className="truncate text-xs text-fg-muted">
                  {[o.rut && `RUT ${formatRut(o.rut)}`, o.region, o.area_trabajo].filter(Boolean).join(" · ")}
                </p>
                <p className="truncate text-xs text-fg-muted">
                  {o.admin_nombre ? `Admin: ${o.admin_nombre} (${o.admin_email})` : "Sin administrador asignado"}
                </p>
              </div>
            </div>
            <div className="flex items-center gap-3">
              {o.calificacion_promedio != null && <Stars value={o.calificacion_promedio} size={14} />}
              <Badge tone="blue">{o.num_oportunidades ?? 0} voluntariados</Badge>
              <Button size="sm" variant="ghost" className="text-red-600" onClick={() => setDeleting(o)} aria-label={`Eliminar ${o.nombre}`}>
                <Trash2 className="h-4 w-4" />
              </Button>
            </div>
          </li>
        ))}
      </FilasAnimadas>
      </Card>
      )}
      <ConfirmModal
        open={!!deleting}
        onClose={() => { setDeleting(null); setMotivo(""); }}
        onConfirm={eliminar}
        loading={busy}
        danger
        title="Eliminar organización"
        confirmLabel="Eliminar"
        message={
          <>
            Vas a eliminar <strong>{deleting?.nombre}</strong> junto con sus voluntariados y postulaciones asociadas. El administrador de la organización
            volverá a ser voluntario y recibirá el motivo por correo. Esta acción no se puede deshacer.
            <span className="mt-4 block">
              <label htmlFor="motivo-eliminacion" className="mb-1 block text-sm font-semibold text-fg">
                Motivo <span aria-hidden className="text-red-600">*</span>
              </label>
              <Textarea
                id="motivo-eliminacion"
                value={motivo}
                onChange={(e) => setMotivo(e.target.value)}
                placeholder="Ej.: organización duplicada, incumple las reglas…"
                className="min-h-20"
              />
            </span>
          </>
        }
      />
    </>
  );
}
