"use client";

import { CalendarCheck, Check } from "lucide-react";
import { useMemo, useState } from "react";
import { Alert, Button, Card, EmptyState, ErrorState, Input, Spinner } from "@/components/ui";
import { useApi } from "@/hooks/useApi";
import { apiFetch } from "@/lib/api";
import { cn } from "@/lib/format";
import type { Oportunidad, Postulante } from "@/lib/types";
import { useToast } from "@/providers/ToastProvider";

type AsistenciaDia = { postulacion_id: number; presente: boolean };
type ResumenFila = { postulacion_id: number; dias_lista: number; dias_presente: number };

const hoyISO = () => new Date().toISOString().slice(0, 10);

/** Lista de asistencia por día + resumen por voluntario (P3). */
export default function AsistenciaPanel({
  o,
  seleccionados,
  escribe,
}: {
  o: Oportunidad;
  seleccionados: Postulante[];
  escribe: boolean;
}) {
  const toast = useToast();
  const [fecha, setFecha] = useState(() => {
    const hoy = hoyISO();
    if (o.fecha_inicio_voluntariado && hoy < o.fecha_inicio_voluntariado) return o.fecha_inicio_voluntariado;
    if (o.fecha_fin_voluntariado && hoy > o.fecha_fin_voluntariado) return o.fecha_fin_voluntariado;
    return hoy;
  });
  const dia = useApi<AsistenciaDia[]>(`/oportunidades/${o.id}/asistencias?fecha=${fecha}`);
  const resumen = useApi<ResumenFila[]>(`/oportunidades/${o.id}/asistencias/resumen`);
  // Ediciones locales sobre la lista cargada (solo del día seleccionado).
  const [edit, setEdit] = useState<{ fecha: string; map: Record<number, boolean> }>({ fecha, map: {} });
  const [saving, setSaving] = useState(false);

  const base = useMemo(() => Object.fromEntries((dia.data ?? []).map((r) => [r.postulacion_id, r.presente])), [dia.data]);
  const ediciones = edit.fecha === fecha ? edit.map : {};
  const marcaDe = (id: number) => ediciones[id] ?? base[id] ?? true; // sin lista previa, todos presentes
  const dirty = Object.keys(ediciones).length > 0;

  const resumenPorId = useMemo(() => Object.fromEntries((resumen.data ?? []).map((r) => [r.postulacion_id, r])), [resumen.data]);

  async function guardar() {
    setSaving(true);
    try {
      await apiFetch(`/oportunidades/${o.id}/asistencias`, {
        method: "PUT",
        body: {
          fecha,
          registros: seleccionados.map((p) => ({ postulacion_id: p.id, presente: marcaDe(p.id) })),
        },
      });
      toast("Asistencia guardada");
      setEdit({ fecha, map: {} });
      resumen.reload();
    } catch (err) {
      toast((err as Error).message, "error");
    } finally {
      setSaving(false);
    }
  }

  if (!seleccionados.length) {
    return (
      <EmptyState
        icon={CalendarCheck}
        title="Aún no hay voluntarios seleccionados"
        description="Cuando el administrador seleccione postulantes, aquí podrás pasar lista por día."
      />
    );
  }

  const maxFecha = o.fecha_fin_voluntariado && o.fecha_fin_voluntariado < hoyISO() ? o.fecha_fin_voluntariado : hoyISO();

  return (
    <div className="space-y-6">
      <Card className="p-5 sm:p-6">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <h2 className="font-semibold text-fg">Lista del día</h2>
            <p className="mt-1 text-sm text-fg-muted">Marca presentes y ausentes; puedes corregir días anteriores del período.</p>
          </div>
          <div className="w-44">
            <label htmlFor="fecha-asistencia" className="mb-1 block text-xs font-medium text-fg-muted">
              Fecha
            </label>
            <Input
              id="fecha-asistencia"
              type="date"
              value={fecha}
              min={o.fecha_inicio_voluntariado ?? undefined}
              max={maxFecha}
              onChange={(e) => e.target.value && setFecha(e.target.value)}
            />
          </div>
        </div>

        {!escribe && (
          <Alert tone="blue" className="mt-4">
            Solo el tutor del voluntariado o un administrador de la organización puede hacer esto.
          </Alert>
        )}

        {dia.loading && !dia.data ? (
          <Spinner label="Cargando lista…" className="py-10" />
        ) : dia.error ? (
          <ErrorState message={dia.error} onRetry={dia.reload} />
        ) : (
          <ul className="mt-4 divide-y divide-border">
            {seleccionados.map((p) => {
              const presente = marcaDe(p.id);
              return (
                <li key={p.id} className="flex items-center justify-between gap-3 py-2.5">
                  <span className="min-w-0 truncate text-sm font-medium text-fg">{p.usuario_nombre}</span>
                  {escribe ? (
                    <div className="flex shrink-0 gap-1.5">
                      {[true, false].map((v) => (
                        <button
                          key={String(v)}
                          type="button"
                          onClick={() => setEdit((e) => ({ fecha, map: { ...(e.fecha === fecha ? e.map : {}), [p.id]: v } }))}
                          className={cn(
                            "rounded-md border-[1.5px] px-3 py-1.5 text-xs font-semibold transition-colors",
                            presente === v
                              ? v
                                ? "border-emerald-600 bg-emerald-600 text-white"
                                : "border-red-500 bg-red-500 text-white"
                              : "border-border text-fg-muted hover:text-fg",
                          )}
                        >
                          {v ? "Presente" : "Ausente"}
                        </button>
                      ))}
                    </div>
                  ) : (
                    <span
                      className={cn(
                        "inline-flex shrink-0 items-center gap-1 rounded-md px-2.5 py-1 text-xs font-semibold",
                        presente ? "bg-emerald-50 text-emerald-800" : "bg-red-50 text-red-700",
                      )}
                    >
                      <Check className="h-3 w-3" />
                      {presente ? "Presente" : "Ausente"}
                    </span>
                  )}
                </li>
              );
            })}
          </ul>
        )}

        {escribe && !dia.loading && !dia.error && (
          <div className="mt-4 flex items-center gap-3">
            <Button onClick={guardar} loading={saving} disabled={!dirty}>
              Guardar asistencia
            </Button>
            {dirty && <span className="text-xs text-fg-muted">Cambios sin guardar</span>}
          </div>
        )}
      </Card>

      <Card className="p-5 sm:p-6">
        <h2 className="font-semibold text-fg">Resumen por voluntario</h2>
        {resumen.loading && !resumen.data ? (
          <Spinner label="Cargando resumen…" className="py-8" />
        ) : resumen.error ? (
          <ErrorState message={resumen.error} onRetry={resumen.reload} />
        ) : (
          <ul className="mt-3 divide-y divide-border">
            {seleccionados.map((p) => {
              const r = resumenPorId[p.id];
              return (
                <li key={p.id} className="flex items-center justify-between gap-3 py-2 text-sm">
                  <span className="min-w-0 truncate text-fg">{p.usuario_nombre}</span>
                  <span className="shrink-0 tabular-nums text-fg-muted">
                    {r ? `${r.dias_presente} de ${r.dias_lista} días presente` : "Sin listas aún"}
                  </span>
                </li>
              );
            })}
          </ul>
        )}
      </Card>
    </div>
  );
}
