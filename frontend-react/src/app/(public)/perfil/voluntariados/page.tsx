"use client";

import { ArrowLeft, CheckCircle2, ClipboardList, Clock3, HeartHandshake, XCircle } from "lucide-react";
import Link from "next/link";
import RequireAuth from "@/components/RequireAuth";
import { TarjetaPostulacion, usePostulacionesAcciones } from "@/components/perfil/PostulacionesTab";
import { Badge, EmptyState, ErrorState, LinkButton, PageHeader, Spinner } from "@/components/ui";
import { useApi } from "@/hooks/useApi";
import { ESTADO_POSTULACION_TONE } from "@/lib/constants";
import type { PostulacionUsuario } from "@/lib/types";

const EN_PROCESO = ["Pendiente de revisión", "Pre-seleccionado", "Etapa de entrevista", "En lista de espera"];

type Grupo = { titulo: string; detalle: string; items: PostulacionUsuario[] };

function agrupar(lista: PostulacionUsuario[]): Grupo[] {
  const grupos: Grupo[] = [
    {
      titulo: "En proceso de selección",
      detalle: "La organización aún está revisando tu postulación.",
      items: lista.filter((p) => EN_PROCESO.includes(p.estado)),
    },
    {
      titulo: "Seleccionado/a",
      detalle: "Fuiste aceptado: confirma tu participación y completa el voluntariado.",
      items: lista.filter((p) => p.estado === "Seleccionado"),
    },
    {
      titulo: "No seleccionado",
      detalle: "La organización no te eligió para estos voluntariados.",
      items: lista.filter((p) => p.estado === "No seleccionado"),
    },
    {
      titulo: "Postulaciones retiradas",
      detalle: "Tú retiraste estas postulaciones.",
      items: lista.filter((p) => p.estado === "Declinada por usuario"),
    },
  ];
  return grupos.filter((g) => g.items.length > 0);
}

function ResumenChips({ lista }: { lista: PostulacionUsuario[] }) {
  const chips = [
    { icon: Clock3, label: "En proceso", n: lista.filter((p) => EN_PROCESO.includes(p.estado)).length, tone: "amber" as const },
    { icon: CheckCircle2, label: "Seleccionado", n: lista.filter((p) => p.estado === "Seleccionado").length, tone: "green" as const },
    { icon: XCircle, label: "No seleccionado", n: lista.filter((p) => p.estado === "No seleccionado").length, tone: "red" as const },
    { icon: ClipboardList, label: "Retiradas", n: lista.filter((p) => p.estado === "Declinada por usuario").length, tone: "neutral" as const },
  ];
  return (
    <div className="flex flex-wrap gap-2">
      {chips.map((c) => (
        <Badge key={c.label} tone={c.tone} className="px-3 py-1.5 text-sm">
          <c.icon className="h-4 w-4" /> {c.label}: {c.n}
        </Badge>
      ))}
    </div>
  );
}

function Voluntariados() {
  const { data, loading, error, reload, setData } = useApi<PostulacionUsuario[]>("/usuarios/me/postulaciones");
  const { busy, run, modales, setDeclining, setReviewing } = usePostulacionesAcciones(setData);

  if (loading && !data) return <div className="mx-auto max-w-5xl px-4 py-10"><Spinner /></div>;
  if (error) return <div className="mx-auto max-w-5xl px-4 py-10"><ErrorState message={error} onRetry={reload} /></div>;

  const lista = data ?? [];
  const grupos = agrupar(lista);

  return (
    <div className="mx-auto max-w-5xl px-4 py-10 sm:px-6 lg:px-8">
      <Link href="/perfil" className="inline-flex items-center gap-1.5 text-sm font-medium text-fg-muted transition-colors hover:text-fg">
        <ArrowLeft className="h-4 w-4" /> Volver a mi perfil
      </Link>
      <div className="mt-3">
        <PageHeader
          title="Mis voluntariados"
          description="El estado de todas tus postulaciones: en revisión, seleccionadas, no seleccionadas y retiradas."
        />
      </div>
      {lista.length > 0 && (
        <div className="mb-6">
          <ResumenChips lista={lista} />
        </div>
      )}
      {!lista.length ? (
        <EmptyState
          icon={HeartHandshake}
          title="Aún no has postulado"
          description="Explora los voluntariados abiertos y súmate a una causa."
          action={<LinkButton href="/oportunidades">Ver oportunidades</LinkButton>}
        />
      ) : (
        <div className="space-y-8">
          {grupos.map((g) => (
            <section key={g.titulo}>
              <div className="mb-3 flex flex-wrap items-baseline gap-x-3">
                <h2 className="text-lg font-semibold text-fg">{g.titulo}</h2>
                <Badge tone={ESTADO_POSTULACION_TONE[g.items[0].estado] ?? "neutral"}>{g.items.length}</Badge>
                <span className="text-xs text-fg-muted">{g.detalle}</span>
              </div>
              <div className="space-y-4">
                {g.items.map((p) => (
                  <TarjetaPostulacion key={p.id} p={p} busy={busy} onAccion={run} onDeclin={setDeclining} onReview={setReviewing} />
                ))}
              </div>
            </section>
          ))}
        </div>
      )}
      {modales}
    </div>
  );
}

export default function VoluntariadosPage() {
  return (
    <RequireAuth roles={["user", "organizacion"]}>
      {() => <Voluntariados />}
    </RequireAuth>
  );
}
