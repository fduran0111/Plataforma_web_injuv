"use client";

import { Download, FileText, Video } from "lucide-react";
import { useState } from "react";
import { Button, ErrorState, Spinner } from "@/components/ui";
import { useApi } from "@/hooks/useApi";
import { downloadFile } from "@/lib/api";
import { formatBytes } from "@/lib/format";
import type { Documento } from "@/lib/types";
import { useToast } from "@/providers/ToastProvider";

export default function AcademiaActividad({ id }: { id: number }) {
  const { data, loading, error, reload } = useApi<Documento[]>(`/academia/documentos?oportunidad_id=${id}`);
  const [busy, setBusy] = useState<number | null>(null);
  const toast = useToast();
  async function descargar(d: Documento) {
    setBusy(d.id);
    try {
      await downloadFile(`/repositorio/academia/${d.id}/descargar`, d.nombre_archivo);
    } catch (e) {
      toast((e as Error).message, "error");
    } finally {
      setBusy(null);
    }
  }
  return (
    <section id="academia" className="mt-10 scroll-mt-24 border-t border-border pt-8">
      <h2 className="text-h2">Academia del voluntariado</h2>
      <p className="mt-2 text-fg-secondary">Material de la organización para preparar y acompañar tu participación.</p>
      {loading && <Spinner />}
      {error && <ErrorState message={error} onRetry={reload} />}
      {data?.length === 0 && <p className="mt-4 text-sm text-fg-muted">La organización aún no ha publicado cápsulas para esta actividad.</p>}
      <ul className="mt-4 divide-y divide-border">{data?.map(d => {
        const Icon = d.archivo_mime?.startsWith("video/") ? Video : FileText;
        return <li key={d.id} className="flex flex-wrap items-center gap-4 py-4">
          <Icon aria-hidden className="size-5 text-brand" />
          <div className="min-w-40 flex-1"><h3 className="font-semibold">{d.nombre_archivo}</h3><p className="text-sm text-fg-muted">{d.descripcion}</p></div>
          <Button size="sm" variant="outline" loading={busy === d.id} disabled={busy !== null} onClick={() => descargar(d)}><Download className="size-4" /> Descargar {formatBytes(d.archivo_tamano_bytes)}</Button>
        </li>;
      })}</ul>
    </section>
  );
}
