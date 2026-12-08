"use client";

import { ChevronDown, Download, ExternalLink, HeartHandshake, Mail, MessageSquareQuote, Star, Users } from "lucide-react";
import { useState } from "react";
import { Button, Card, LinkButton, PageHeader, Spinner, StatCard } from "@/components/ui";
import { useApi } from "@/hooks/useApi";
import { downloadFile } from "@/lib/api";
import { MESES } from "@/lib/constants";
import { formatNumber } from "@/lib/format";
import { esAdminOrganizacion } from "@/lib/permisos";
import type { Oportunidad, Organizacion } from "@/lib/types";
import { useAuth } from "@/providers/AuthProvider";
import { useToast } from "@/providers/ToastProvider";

export default function OrganizacionResumenPage() {
  const org = useApi<Organizacion>("/organizaciones/mia");
  const ops = useApi<Oportunidad[]>("/oportunidades/mias");
  const { user } = useAuth();
  const esAdminOrg = esAdminOrganizacion(user);
  const toast = useToast();
  const [descargando, setDescargando] = useState(false);
  const [menuAbierto, setMenuAbierto] = useState(false);
  const hoy = new Date();
  const meses = Array.from({ length: 12 }, (_, i) => {
    const d = new Date(hoy.getFullYear(), hoy.getMonth() - i, 1);
    const nombre = MESES[d.getMonth()];
    return { value: `${d.getFullYear()}-${d.getMonth() + 1}`, label: `${nombre.charAt(0).toUpperCase()}${nombre.slice(1)} ${d.getFullYear()}` };
  });

  async function descargarImpacto(periodo: string) {
    setMenuAbierto(false);
    setDescargando(true);
    const [anio, mes] = periodo.split("-");
    try {
      await downloadFile(`/organizaciones/mia/reporte-impacto${periodo ? `?anio=${anio}&mes=${mes}` : ""}`, "reporte_impacto.xlsx");
    } catch {
      toast("No se pudo descargar el reporte. Inténtalo de nuevo.", "error");
    } finally {
      setDescargando(false);
    }
  }

  if (org.loading && !org.data) return <Spinner label="Cargando tu organización…" />;
  const o = org.data;
  const abiertas = (ops.data ?? []).filter((op) => op.estado !== "cerrada");
  const postulaciones = (ops.data ?? []).reduce((acc, op) => acc + op.num_postulaciones, 0);

  return (
    <>
      <PageHeader
        title={`Hola, ${o?.nombre ?? ""}`}
        description="Así va tu organización en la plataforma."
        actions={
          <>
            {o && (
              <LinkButton href={`/organizaciones/${o.id}`} variant="outline" size="sm">
                <ExternalLink className="h-4 w-4" /> Ver perfil público
              </LinkButton>
            )}
            {esAdminOrg && (
              <div className="relative">
                <Button
                  variant="outline"
                  size="sm"
                  loading={descargando}
                  onClick={() => setMenuAbierto((v) => !v)}
                  aria-haspopup="menu"
                  aria-expanded={menuAbierto}
                >
                  <Download aria-hidden className="h-4 w-4" /> Reporte de impacto <ChevronDown aria-hidden className="h-3.5 w-3.5" />
                </Button>
                {menuAbierto && (
                  <>
                    <button
                      type="button"
                      aria-hidden
                      tabIndex={-1}
                      className="fixed inset-0 z-40 cursor-default"
                      onClick={() => setMenuAbierto(false)}
                    />
                    <div
                      role="menu"
                      aria-label="Período del reporte"
                      className="absolute right-0 z-50 mt-1.5 max-h-72 w-48 overflow-y-auto rounded-xl border border-tinta/10 bg-surface p-1 shadow-lg"
                    >
                      {[{ value: "", label: "Todo el historial" }, ...meses].map((m) => (
                        <button
                          key={m.value || "todo"}
                          type="button"
                          role="menuitem"
                          className="w-full rounded-lg px-3 py-2 text-left text-sm text-fg-secondary transition-colors hover:bg-tinta/[0.05] hover:text-fg"
                          onClick={() => descargarImpacto(m.value)}
                        >
                          {m.label}
                        </button>
                      ))}
                    </div>
                  </>
                )}
              </div>
            )}
            {esAdminOrg && (
              <LinkButton href="/organizacion/oportunidades?nueva=1" size="sm">
                <HeartHandshake className="h-4 w-4" /> Publicar voluntariado
              </LinkButton>
            )}
          </>
        }
      />
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <StatCard icon={HeartHandshake} label="Voluntariados abiertos" value={abiertas.length} hint={`${ops.data?.length ?? 0} en total`} tone="blue" />
        <StatCard icon={Users} label="Postulaciones recibidas" value={formatNumber(postulaciones)} tone="violet" />
        <StatCard
          icon={Star}
          label="Calificación promedio"
          value={o?.calificacion_promedio != null ? `${o.calificacion_promedio} / 5` : "Sin reseñas"}
          tone="amber"
        />
        <StatCard
          icon={Mail}
          label="Correo de contacto"
          value={<span className="block truncate text-base">{o?.email_contacto || "Sin configurar"}</span>}
          tone="green"
        />
      </div>

      <div className="mt-8 grid gap-4 lg:grid-cols-2">
        <Card className="p-6">
          <h2 className="font-semibold text-fg">Voluntariados abiertos</h2>
          {!abiertas.length ? (
            <p className="mt-3 text-sm text-fg-muted">No tienes voluntariados abiertos. Publica uno para empezar a recibir postulaciones.</p>
          ) : (
            <ul className="mt-3 divide-y divide-tinta/10">
              {abiertas.slice(0, 5).map((op) => (
                <li key={op.id} className="flex items-center justify-between gap-3 py-3 text-sm">
                  <a href={`/organizacion/oportunidades/${op.id}`} className="truncate font-medium text-fg hover:text-brand">
                    {op.titulo}
                  </a>
                  <span className="shrink-0 text-fg-muted">{op.num_postulaciones} postulantes</span>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Card className="p-6">
          <h2 className="flex items-center gap-2 font-semibold text-fg">
            <MessageSquareQuote className="h-4 w-4 text-brand" /> Recomendación
          </h2>
          <p className="mt-3 text-sm leading-relaxed text-fg-muted">
            Mantén actualizado el perfil de tu organización con logo, descripción y certificaciones: los voluntarios confían más en organizaciones
            verificadas. Después de cada actividad, registra la asistencia y las horas para emitir los certificados.
          </p>
        </Card>
      </div>
    </>
  );
}
