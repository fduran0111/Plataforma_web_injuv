"use client";

import { useState, type FormEvent } from "react";
import { Alert, Badge, Button, Card, ErrorState, Field, Input, PageHeader, Spinner, Textarea } from "@/components/ui";
import { useApi } from "@/hooks/useApi";
import { apiFetch } from "@/lib/api";
import { ESTADO_DOC_LABEL, ESTADO_DOC_TONE } from "@/lib/constants";
import type { Documento } from "@/lib/types";
import { useToast } from "@/providers/ToastProvider";

export default function BibliotecaOrgPage() {
  const {data, error, loading, reload} = useApi<Documento[]>("/organizaciones/mia/biblioteca");
  const tematicas = useApi<{id: number; nombre: string}[]>("/biblioteca/tematicas");
  const [busy, setBusy] = useState(false);
  const [mensaje, setMensaje] = useState("");
  const toast = useToast();

  async function enviar(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const body = new FormData(form);
    setBusy(true);
    setMensaje("");
    try {
      await apiFetch("/organizaciones/mia/biblioteca", {method: "POST", body});
      form.reset();
      toast("Material enviado a INJUV para revisión");
      reload();
    } catch (err) {
      setMensaje((err as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <PageHeader title="Biblioteca" description="Propón guías, estudios y otros documentos de interés general. INJUV los revisa antes de que aparezcan en la biblioteca pública." />
      <div className="grid items-start gap-8 lg:grid-cols-2">
        <Card className="p-6">
          <h2 className="mb-4 text-h3">Proponer un material</h2>
          <form onSubmit={enviar} className="space-y-4">
            <Field label="Título" required>{id => <Input id={id} name="nombre_archivo" minLength={2} maxLength={255} required />}</Field>
            <Field label="Descripción">{id => <Textarea id={id} name="descripcion" maxLength={500} />}</Field>
            <Field label="Temática">
              {id => (
                <select id={id} name="tematica_id" className="w-full rounded-xl border border-border bg-papel px-4 py-2.5 text-sm text-fg">
                  <option value="">Sin temática</option>
                  {(tematicas.data ?? []).map(t => <option key={t.id} value={t.id}>{t.nombre}</option>)}
                </select>
              )}
            </Field>
            <Field label="Documento" required hint="PDF o documento de oficina, hasta 25 MB.">{id => <input id={id} name="archivo" type="file" required accept=".pdf,.doc,.docx,.xls,.xlsx,.ppt,.pptx,.txt,.odt,.ods,.odp" className="block w-full text-sm" />}</Field>
            {mensaje && <Alert>{mensaje}</Alert>}
            <Button type="submit" loading={busy}>Enviar a revisión</Button>
          </form>
        </Card>
        <section>
          <h2 className="mb-4 text-h3">Materiales enviados</h2>
          {loading && <Spinner />}
          {error && <ErrorState message={error} onRetry={reload} />}
          {data?.length === 0 && <p>Todavía no has enviado documentos a la Biblioteca.</p>}
          <ul className="divide-y divide-border">{data?.map(d => (
            <li key={d.id} className="grid grid-cols-[minmax(0,1fr)_auto] items-start gap-x-3 gap-y-1 py-3">
              <span className="break-words">{d.nombre_archivo}</span>
              <Badge tone={ESTADO_DOC_TONE[d.estado ?? "pendiente"]}>{ESTADO_DOC_LABEL[d.estado ?? "pendiente"]}</Badge>
              {d.motivo_rechazo && <p className="col-span-2 break-words text-sm text-fg-secondary">Motivo: {d.motivo_rechazo}</p>}
            </li>
          ))}</ul>
        </section>
      </div>
    </>
  );
}
