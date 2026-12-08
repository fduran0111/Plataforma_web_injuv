"use client";

import { BookOpen, Building2, Clock, Download, GraduationCap, HeartHandshake, Inbox, Newspaper, Users, UserCheck } from "lucide-react";
import * as m from "motion/react-m";
import Link from "next/link";
import { useState } from "react";
import BarChart, { HBarChart, type TonoGrafico } from "@/components/admin/BarChart";
import RollingNumber from "@/components/home/RollingNumber";
import { Button, Card, ErrorState, LinkButton, PageHeader, Select, Spinner } from "@/components/ui";
import { useApi } from "@/hooks/useApi";
import { downloadFile } from "@/lib/api";
import { MESES, REGIONES } from "@/lib/constants";
import { cn, formatNumber } from "@/lib/format";
import type { EstadisticasAdmin, Organizacion, Serie } from "@/lib/types";
import { useAuth } from "@/providers/AuthProvider";
import { useToast } from "@/providers/ToastProvider";

const EASE = [0.23, 1, 0.32, 1] as const;
const ENTRADA = { hidden: { opacity: 0, y: 16 }, show: { opacity: 1, y: 0, transition: { duration: 0.5, ease: EASE } } };

function Kpi({
  icon: Icon,
  label,
  value,
  parte,
  parteLabel,
}: {
  icon: React.ComponentType<{ className?: string }>;
  label: string;
  value: number;
  /** Cuántos de `value` cumplen la condición que describe `parteLabel`. */
  parte?: number;
  parteLabel?: string;
}) {
  const pct = parte !== undefined && value > 0 ? Math.round((parte / value) * 100) : null;
  return (
    <m.div variants={ENTRADA} className="flex flex-col gap-4 p-4 sm:p-6">
      <div className="flex items-center gap-2.5 text-sm font-medium text-fg-muted">
        <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-brand-soft text-brand">
          <Icon className="h-4 w-4" />
        </span>
        {label}
      </div>
      <p className="font-display text-[clamp(1.875rem,1.4rem+1.4vw,2.5rem)] leading-none tracking-[-0.02em] text-fg">
        <RollingNumber value={value} />
      </p>
      {pct !== null && (
        <div className="mt-auto">
          <div className="mb-2 h-1.5 overflow-hidden rounded-full bg-tinta/[0.06]" aria-hidden>
            <m.div
              className="h-full origin-left rounded-full bg-ambar"
              style={{ width: `${pct}%` }}
              variants={{ hidden: { scaleX: 0 }, show: { scaleX: 1, transition: { duration: 0.9, ease: EASE, delay: 0.3 } } }}
            />
          </div>
          <p className="text-xs text-fg-muted">
            <span className="font-semibold tabular-nums text-fg-secondary">{pct}%</span> · {formatNumber(parte ?? 0)} de {formatNumber(value)} {parteLabel}
          </p>
        </div>
      )}
    </m.div>
  );
}

function Mini({
  icon: Icon,
  label,
  value,
  hint,
  href,
  alerta,
}: {
  icon: React.ComponentType<{ className?: string }>;
  label: string;
  value: number;
  hint?: string;
  href?: string;
  alerta?: string;
}) {
  return (
    <m.div variants={ENTRADA}>
      <Card className="flex h-full items-center gap-4 p-5">
        <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-tinta text-ambar">
          <Icon className="h-5 w-5" />
        </span>
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm text-fg-muted">{label}</p>
          <p className="flex flex-wrap items-baseline gap-x-2 font-display text-2xl leading-tight text-fg tabular-nums">
            {formatNumber(value)}
            {hint && <span className="font-sans text-xs font-normal text-fg-muted">{hint}</span>}
            {alerta && href && (
              <Link
                href={href}
                className="self-center rounded-full bg-ambar/20 px-2 py-0.5 font-sans text-xs font-semibold text-[#8a5a0b] transition-colors hover:bg-ambar/35"
              >
                {alerta}
              </Link>
            )}
          </p>
        </div>
      </Card>
    </m.div>
  );
}

function Grafico({ titulo, serie, tono, porDia }: { titulo: string; serie: Serie | null; tono: TonoGrafico; porDia?: boolean }) {
  if (!serie)
    return (
      <m.div variants={ENTRADA}>
        <Card className="h-full p-6">
          <h3 className="text-sm font-semibold text-fg">{titulo}</h3>
          <p className="mt-4 text-sm text-fg-muted">No aplica al filtrar por organización: los usuarios no pertenecen a una organización.</p>
        </Card>
      </m.div>
    );
  const total = serie.reduce((a, d) => a + d.cantidad, 0);
  const pico = serie.reduce((a, d) => (d.cantidad > a.cantidad ? d : a), serie[0] ?? { label: "", cantidad: 0 });
  return (
    <m.div variants={ENTRADA}>
      <Card className="h-full p-6">
        <div className="mb-6 flex items-start justify-between gap-4">
          <div>
            <h3 className="text-sm font-semibold text-fg">{titulo}</h3>
            <p className="mt-1 font-display text-3xl leading-none text-fg tabular-nums">{formatNumber(total)}</p>
          </div>
          {pico.cantidad > 0 && (
            <p className="rounded-full bg-tinta/[0.05] px-2.5 py-1 text-xs text-fg-muted">
              Mayor: <span className="font-semibold text-fg-secondary">{porDia ? `día ${pico.label}` : pico.label}</span>
            </p>
          )}
        </div>
        <BarChart data={serie} tono={tono} />
      </Card>
    </m.div>
  );
}

function Ranking({ titulo, serie, tono, total, base }: { titulo: string; serie: Serie; tono?: TonoGrafico; total: number; base: string }) {
  return (
    <m.div variants={ENTRADA}>
      <Card className="h-full p-6">
        <h3 className="text-sm font-semibold text-fg">{titulo}</h3>
        {serie.length ? (
          <>
            <p className="mb-5 mt-1 text-xs text-fg-muted">
              Porcentaje del total de {base}{"\u00a0"}(<span className="tabular-nums">{formatNumber(total)}</span>).
            </p>
            <HBarChart data={serie} total={total} tono={tono} />
          </>
        ) : (
          <p className="mt-4 text-sm text-fg-muted">Sin registros para este año y estos filtros.</p>
        )}
      </Card>
    </m.div>
  );
}

const suma = (serie: Serie) => serie.reduce((a, d) => a + d.cantidad, 0);

const grupo = (stagger = 0.07) => ({
  initial: "hidden" as const,
  animate: "show" as const,
  variants: { hidden: {}, show: { transition: { staggerChildren: stagger } } },
});

export default function AdminResumenPage() {
  const { user } = useAuth();
  const [anio, setAnio] = useState(String(new Date().getFullYear()));
  const [mes, setMes] = useState("");
  const [region, setRegion] = useState("");
  const [organizacionId, setOrganizacionId] = useState("");
  const consulta = new URLSearchParams({
    anio,
    ...(mes && { mes }),
    ...(region && { region }),
    ...(organizacionId && { organizacion_id: organizacionId }),
  }).toString();
  const { data, loading, error, reload } = useApi<EstadisticasAdmin>(`/admin/estadisticas?${consulta}`);
  const organizaciones = useApi<Organizacion[]>("/admin/organizaciones");

  const [descargando, setDescargando] = useState(false);
  const toast = useToast();

  async function descargar() {
    setDescargando(true);
    try {
      await downloadFile(`/admin/estadisticas/exportar?${consulta}`, `estadisticas_injuv_${anio}${mes ? `_${mes.padStart(2, "0")}` : ""}.xlsx`);
    } catch {
      toast("No se pudo descargar el Excel. Inténtalo de nuevo.", "error");
    } finally {
      setDescargando(false);
    }
  }

  if (loading && !data) return <Spinner label="Cargando estadísticas…" />;
  if (error || !data) return <ErrorState message={error ?? "Error"} onRetry={reload} />;
  const r = data.resumen;
  // Años con registros (el actual siempre aparece).
  const anios = data.anios;
  // Lo que describe la pantalla sale de la respuesta, no de los selectores: así no se adelanta a los datos.
  const filtrosActivos = [
    data.filtros.region && `en ${data.filtros.region}`,
    data.filtros.organizacion && `de ${data.filtros.organizacion}`,
  ].filter(Boolean).join(", ");
  const periodo = data.mes ? `${MESES[data.mes - 1]} de ${data.anio}` : String(data.anio);
  const clave = `${periodo}-${filtrosActivos}`;

  return (
    <>
      <PageHeader
        title={user?.nombre ? `Hola, ${user.nombre}` : "Resumen de la plataforma"}
        description="Totales acumulados desde el inicio de la plataforma. La actividad por año está más abajo."
        actions={
          r.solicitudes_pendientes > 0 && (
            <LinkButton href="/admin/solicitudes" size="sm">
              <Inbox className="h-4 w-4" /> {r.solicitudes_pendientes} solicitudes pendientes
            </LinkButton>
          )
        }
      />

      <m.div
        {...grupo(0.08)}
        className="grid gap-px overflow-hidden rounded-2xl border border-tinta/[0.08] bg-tinta/[0.08] shadow-[0_1px_2px_rgb(15_27_45/0.04),0_4px_16px_-8px_rgb(15_27_45/0.08)] grid-cols-2 xl:grid-cols-4 [&>*]:bg-surface"
      >
        <Kpi icon={Users} label="Usuarios registrados" value={r.usuarios} parte={r.voluntarios} parteLabel="son voluntarios" />
        <Kpi icon={Building2} label="Organizaciones" value={r.organizaciones} />
        <Kpi icon={HeartHandshake} label="Voluntariados" value={r.oportunidades} parte={r.oportunidades_abiertas} parteLabel="con convocatoria abierta" />
        <Kpi icon={UserCheck} label="Postulaciones" value={r.postulaciones} parte={r.seleccionados} parteLabel="seleccionadas" />
      </m.div>

      <m.div {...grupo(0.06)} className="mt-4 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Mini icon={Clock} label="Horas de voluntariado" value={r.horas_voluntariado} />
        <Mini icon={Newspaper} label="Noticias publicadas" value={r.noticias} />
        <Mini icon={BookOpen} label="Biblioteca" value={r.documentos_biblioteca} hint="documentos" href="/admin/repositorio"
          alerta={r.biblioteca_pendientes > 0 ? `${formatNumber(r.biblioteca_pendientes)} por revisar` : undefined} />
        <Mini
          icon={GraduationCap}
          label="Academia"
          value={r.documentos_academia}
          href="/admin/repositorio"
        />
      </m.div>

      <div className="mt-12">
        <h2 className="font-display text-2xl text-fg">{data.mes ? `Actividad de ${periodo}` : `Actividad del año ${data.anio}`}</h2>
        <p className="mt-1 text-sm text-fg-muted">
          Solo registros creados en {periodo}
          {filtrosActivos ? `, ${filtrosActivos}` : ""}. Pasa el mouse sobre una barra para ver la cifra {data.mes ? "de cada día" : "de cada mes"}.
        </p>
        <div className="mt-4 flex flex-wrap items-center gap-3">
        <Select
          aria-label="Mes"
          className="w-full sm:w-44"
          value={mes}
          onChange={(e) => setMes(e.target.value)}
          options={MESES.map((m, i) => ({ value: i + 1, label: m.charAt(0).toUpperCase() + m.slice(1) }))}
          placeholder="Todo el año"
        />
        <Select
          aria-label="Región"
          className="w-full sm:w-60"
          value={region}
          onChange={(e) => setRegion(e.target.value)}
          options={REGIONES as unknown as string[]}
          placeholder="Todas las regiones"
        />
        <Select
          aria-label="Organización"
          className="w-full sm:w-60"
          value={organizacionId}
          onChange={(e) => setOrganizacionId(e.target.value)}
          options={(organizaciones.data ?? []).map((o) => ({ value: o.id, label: o.nombre }))}
          placeholder="Todas las organizaciones"
        />
        <div role="radiogroup" aria-label="Año" className="flex flex-wrap rounded-xl bg-tinta/[0.06] p-1">
          {anios.map((a) => (
            <button
              key={a}
              type="button"
              role="radio"
              aria-checked={anio === String(a)}
              onClick={() => setAnio(String(a))}
              className={cn(
                "relative rounded-lg px-3.5 py-1.5 text-sm font-semibold tabular-nums transition-colors duration-200 focus-visible:outline-2 focus-visible:outline-brand",
                anio === String(a) ? "bg-surface text-fg shadow-[0_1px_3px_rgb(15_27_45/0.12)]" : "text-fg-muted hover:text-fg",
              )}
            >
              {a}
            </button>
          ))}
        </div>
        <Button variant="outline" size="sm" loading={descargando} onClick={descargar}>
          <Download aria-hidden className="h-4 w-4" /> Descargar Excel
        </Button>
        </div>
      </div>

      <m.div key={`g-${clave}`} {...grupo()} className={cn("mt-5 grid gap-4 lg:grid-cols-3 transition-opacity", loading && "opacity-60")}>
        <Grafico titulo="Nuevos usuarios" serie={data.usuarios_por_mes} tono="brand" porDia={!!data.mes} />
        <Grafico titulo="Voluntariados creados" serie={data.oportunidades_por_mes} tono="ambar" porDia={!!data.mes} />
        <Grafico titulo="Postulaciones" serie={data.postulaciones_por_mes} tono="tinta" porDia={!!data.mes} />
      </m.div>

      <m.div key={`r-${clave}`} {...grupo()} className={cn("mt-4 grid gap-4 lg:grid-cols-3 transition-opacity", loading && "opacity-60")}>
        <Ranking titulo="Voluntariados por área" serie={data.oportunidades_por_area} total={suma(data.oportunidades_por_mes)} base={`voluntariados creados en ${periodo}`} />
        <Ranking titulo="Postulaciones por estado" serie={data.postulaciones_por_estado} tono="tinta" total={suma(data.postulaciones_por_mes)} base={`postulaciones recibidas en ${periodo}`} />
        <Ranking titulo="Organizaciones más activas" serie={data.oportunidades_por_organizacion} tono="ambar" total={suma(data.oportunidades_por_mes)} base={`voluntariados creados en ${periodo}`} />
      </m.div>
    </>
  );
}
