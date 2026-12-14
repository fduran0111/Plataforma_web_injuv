"use client";

import { ArrowRight, ArrowUpRight, Building2, MapPin, Search } from "lucide-react";
import Image from "next/image";
import Link from "next/link";
import { useDeferredValue, useState } from "react";
import Portada from "@/components/public/Portada";
import { Avatar, Button, Card, EmptyState, ErrorState, Select } from "@/components/ui";
import { useListado } from "@/hooks/useListado";
import { fileUrl } from "@/lib/api";
import { REGIONES } from "@/lib/constants";
import type { Organizacion } from "@/lib/types";

const PAISAJES = [
  ["#d7e7e2", "#99c4ba", "#467e77"],
  ["#e9e3d4", "#d2b98e", "#a67e52"],
  ["#e0e9f0", "#aac4d9", "#6b8da8"],
] as const;

function Cubierta({ o }: { o: Organizacion }) {
  const [fondo, cerro, valle] = PAISAJES[o.id % PAISAJES.length];
  const src = o.tiene_banner ? fileUrl.banner(o.id, o.banner_version) : null;
  const [fallido, setFallido] = useState<string | null>(null);
  return (
    <div aria-hidden="true" className="relative aspect-[3.2] shrink-0 overflow-hidden" style={{ backgroundColor: fondo }}>
      {src && src !== fallido ? (
        <Image src={src} alt="" fill loading="lazy" onError={() => setFallido(src)}
          sizes="(min-width: 1280px) 392px, (min-width: 1024px) 33vw, (min-width: 640px) 50vw, 100vw"
          className="object-cover" />
      ) : (
        <svg className="absolute inset-0 h-full w-full" viewBox="0 0 400 125" preserveAspectRatio="xMidYMid slice">
          <g transform={o.id % 2 ? "translate(400) scale(-1 1)" : undefined}>
            <circle cx="305" cy="32" r="17" fill="#fffdf8" opacity=".8" />
            <path d="M-15 98 Q45 99 102 65 T202 52 Q248 70 310 43 T420 34 V136 H-15Z" fill={cerro} />
            <path d="M-15 81 Q45 45 106 77 T223 95 Q301 61 420 88 V136 H-15Z" fill={valle} />
            <path d="M-10 92 Q49 58 107 89 T225 105 Q320 75 414 100 M-10 101 Q49 67 107 98 T225 114 Q320 84 414 109" fill="none" stroke={fondo} opacity=".55" />
          </g>
        </svg>
      )}
    </div>
  );
}

function TarjetaOrganizacion({ o }: { o: Organizacion }) {
  const n = o.num_oportunidades ?? 0;
  const ubicacion = [o.comuna, o.region].filter(Boolean).join(", ");
  return (
    <Link
      href={`/organizaciones/${o.id}`}
      className="group flex min-w-0 flex-col overflow-hidden rounded-2xl border border-border bg-surface text-fg hover:border-brand/60 focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-brand"
    >
      <Cubierta o={o} />
      <div className="relative flex flex-1 flex-col px-5 pb-4 sm:px-6">
        <div aria-hidden="true" className="-mt-7 flex items-end gap-3">
          <Avatar name={o.nombre} src={o.tiene_logo ? fileUrl.logo(o.id, o.logo_version) : null} size={60} className="object-contain ring-4 [&:is(img)]:bg-white" />
          {o.area_trabajo && <span className="line-clamp-1 pb-1 text-sm font-medium text-fg-secondary">{o.area_trabajo}</span>}
        </div>
        <h3 className="mt-4 break-words font-display text-[1.55rem] leading-tight tracking-tight text-balance">{o.nombre}</h3>
        {ubicacion && <p className="mt-2 flex items-baseline gap-1.5 text-sm text-fg-muted"><MapPin aria-hidden className="relative top-0.5 size-3.5 shrink-0" />{ubicacion}</p>}
        <p className="mt-3 mb-5 line-clamp-3 break-words text-sm leading-relaxed text-fg-secondary">{o.descripcion_breve?.trim() || o.descripcion?.trim() || "Esta organización aún no ha publicado una descripción."}</p>
        <div className="mt-auto flex items-center justify-between gap-2 border-t border-border pt-3 text-sm">
          <span><strong className="font-display text-xl tabular-nums">{n}</strong> {n === 1 ? "voluntariado" : "voluntariados"}</span>
          <span className="inline-flex items-center gap-1 font-semibold text-brand group-hover:underline">Ver perfil <ArrowUpRight aria-hidden className="size-4" /></span>
        </div>
      </div>
    </Link>
  );
}

export default function OrganizacionesPage() {
  const [q, setQ] = useState("");
  const [region, setRegion] = useState("");
  const query = useDeferredValue(new URLSearchParams({ ...(q && { q }), ...(region && { region }) }).toString());
  const { data, total, hayMas, loading, cargandoMas, error, reload, verMas } = useListado<Organizacion>(`/organizaciones${query ? `?${query}` : ""}`, 12, 0, true);

  return (
    <>
      <Portada
        tono="organizaciones"
        compacta
        lineas={["Organizaciones"]}
        texto="Conoce a quienes organizan los voluntariados y descubre en qué lugares y causas participan."
      >
        <div className="grid gap-2 md:grid-cols-[1.8fr_1fr]">
          <div className="relative">
            <Search className="pointer-events-none absolute left-4 top-1/2 h-4 w-4 -translate-y-1/2 text-fg-muted" />
            <input aria-label="Buscar" placeholder="Buscar por nombre o área…" className="campo-vivo" value={q} onChange={(e) => setQ(e.target.value)} />
          </div>
          <Select className="select-vivo" aria-label="Región" value={region} onChange={(e) => setRegion(e.target.value)} options={REGIONES} placeholder="Todas las regiones" />
        </div>
      </Portada>

      <div className="mx-auto max-w-7xl px-4 pb-24 pt-14 sm:px-6 lg:px-8 lg:pb-32 lg:pt-20">
        {error && <ErrorState message={error} onRetry={reload} />}
        {(loading || data) && (
          <h2 className="mb-8 font-display text-[clamp(1.75rem,1.2rem+1.8vw,2.75rem)] leading-[1.05] tracking-[-0.025em] text-fg">
            <span className="tabular-nums">{data ? total : "…"}</span> {data && total === 1 ? "organización" : "organizaciones"}
            {region ? ` en ${region}` : " en todo Chile"}
          </h2>
        )}
        {loading && !data && (
          <div role="status" aria-label="Cargando organizaciones">
            <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3" aria-hidden>
              {Array.from({ length: 6 }, (_, i) => (
                <div key={i} className="animate-pulse overflow-hidden rounded-2xl border border-border bg-surface">
                  <div className="aspect-[3.2] bg-papel-strong" />
                  <div className="relative px-5 pb-4 sm:px-6">
                    <div className="-mt-7 size-[60px] rounded-full bg-papel-strong ring-4 ring-surface" />
                    <div className="mt-4 h-14 w-4/5 rounded bg-papel-strong" />
                    <div className="mt-2 h-5 w-1/2 rounded bg-papel-strong" />
                    <div className="mt-3 mb-5 h-16 rounded bg-papel-strong" />
                    <div className="border-t border-border pt-3"><div className="h-7 w-2/3 rounded bg-papel-strong" /></div>
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}
        {data?.length === 0 && <EmptyState icon={Building2} title="No encontramos organizaciones" description="Prueba con otro nombre o región." />}
        {!!data?.length && (
          <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
            {data.map((o) => <TarjetaOrganizacion key={o.id} o={o} />)}
          </div>
        )}
        {hayMas && (
          <div className="mt-10 flex flex-col items-center gap-3">
            <p className="text-sm text-fg-muted tabular-nums">Mostrando {data?.length} de {total}</p>
            <Button variant="outline" size="lg" loading={cargandoMas} onClick={verMas}>Ver más organizaciones</Button>
          </div>
        )}
        <Link href="/perfil/solicitud-organizacion" className="group mt-14 block">
          <Card className="flex items-center gap-4 border-dashed p-5 transition-all group-hover:border-brand/40 sm:p-6">
            <span className="grid h-11 w-11 shrink-0 place-items-center rounded-2xl bg-brand-soft text-brand" aria-hidden>
              <Building2 className="h-5 w-5" />
            </span>
            <span className="min-w-0 flex-1">
              <span className="block font-semibold text-fg">¿Tienes una organización?</span>
              <span className="block text-sm text-fg-muted">Regístrala para publicar voluntariados y gestionar postulantes.</span>
            </span>
            <span className="flex shrink-0 items-center gap-1.5 text-sm font-semibold text-brand transition-transform group-hover:translate-x-1">
              Registrarme <ArrowRight className="h-4 w-4" aria-hidden />
            </span>
          </Card>
        </Link>
      </div>
    </>
  );
}
