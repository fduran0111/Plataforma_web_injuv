"use client";

import { ArrowLeft, ArrowUpRight, Check, CheckCircle2, Mail, Phone, User } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState } from "react";
import { DeadlineBadge } from "@/components/oportunidades/OportunidadCard";
import AcademiaActividad from "@/components/oportunidades/AcademiaActividad";
import Entrada from "@/components/public/Entrada";
import { Alert, Avatar, Badge, Button, Card, ErrorState, LinkButton, Modal, Spinner, Textarea } from "@/components/ui";
import { useApi } from "@/hooks/useApi";
import { apiFetch, fileUrl } from "@/lib/api";
import { ESTADO_POSTULACION_TONE } from "@/lib/constants";
import { cn, daysUntil, formatDate } from "@/lib/format";
import type { Oportunidad, PreguntaOportunidad } from "@/lib/types";
import { useAuth } from "@/providers/AuthProvider";
import { useToast } from "@/providers/ToastProvider";

/**
 * Descripción con formato a partir del texto plano que escribe la organización:
 * líneas con "-", "•" o "*" → lista; una línea corta sin punto final seguida de una lista → subtítulo;
 * el resto, párrafos.
 */
function Descripcion({ texto }: { texto: string }) {
  const lineas = texto.split(/\r?\n/).map((l) => l.trim());
  const esItem = (l: string) => /^[-•*]\s+/.test(l);
  const bloques: React.ReactNode[] = [];
  for (let i = 0; i < lineas.length; i++) {
    const l = lineas[i];
    if (!l) continue;
    if (esItem(l)) {
      const items: string[] = [];
      while (i < lineas.length && esItem(lineas[i])) items.push(lineas[i++].replace(/^[-•*]\s+/, ""));
      i--;
      bloques.push(
        <ul key={i} className="space-y-2.5">
          {items.map((it, j) => (
            <li key={j} className="flex gap-3">
              <span aria-hidden className="mt-[0.7em] h-1.5 w-1.5 shrink-0 rounded-full bg-ambar" />
              <span>{it}</span>
            </li>
          ))}
        </ul>,
      );
    } else if (l.length <= 40 && !/[.:;,]$/.test(l) && esItem(lineas.slice(i + 1).find(Boolean) ?? "")) {
      bloques.push(
        <h3 key={i} className="pt-2 text-h3 text-fg">
          {l}
        </h3>,
      );
    } else {
      bloques.push(<p key={i}>{l}</p>);
    }
  }
  return <div className="mt-6 max-w-[62ch] space-y-4 text-lg leading-[1.7] text-fg-secondary [overflow-wrap:anywhere]">{bloques}</div>;
}

function Cifra({ label, value, i, className }: { label: string; value: React.ReactNode; i: number; className?: string }) {
  return (
    <div className={`cifra-banda min-w-0 ${className ?? ""}`} style={{ "--i": i } as React.CSSProperties}>
      <dt className="truncate text-sm text-papel/65">{label}</dt>
      <dd className="mt-1.5 font-display text-[clamp(1.25rem,1rem+0.9vw,1.75rem)] leading-[1.1] tracking-[-0.02em] text-papel [hyphens:auto] [text-wrap:balance]">{value}</dd>
    </div>
  );
}

export default function OportunidadDetailPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const toast = useToast();
  const { user } = useAuth();
  const { data: op, loading, error, reload } = useApi<Oportunidad>(`/oportunidades/${id}`);
  const [confirm, setConfirm] = useState(false);
  const [sending, setSending] = useState(false);

  if (loading && !op) return <Spinner className="py-32" label="Cargando voluntariado…" />;
  if (error || !op)
    return (
      <div className="mx-auto max-w-3xl px-4 py-16">
        <ErrorState message={error ?? "No encontramos este voluntariado"} onRetry={reload} />
      </div>
    );

  const dias = daysUntil(op.fecha_limite_postulacion);
  const abierta = op.estado !== "cerrada" && (dias === null || dias >= 0);
  const responsable = `${op.responsable_nombre} ${op.responsable_apellido}`.trim();
  // Comuna y región (la provincia repite casi siempre la comuna); sin duplicados.
  const ubicacion = ((op.ubicaciones ?? []).length ? op.ubicaciones : [{ comuna: op.comuna, ciudad: op.ciudad, region: op.region }])
    .map((u) => [...new Map([u.comuna, u.region].filter(Boolean).map((p) => [String(p).trim().toLowerCase(), String(p).trim()])).values()].join(", "))
    .filter(Boolean)
    .join(" · ");
  const avance = op.meta_postulantes ? Math.min(1, op.num_postulaciones / op.meta_postulantes) : null;

  async function postular(respuestas: Record<string, string>) {
    setSending(true);
    try {
      await apiFetch(`/oportunidades/${op!.id}/postular`, {
        method: "POST",
        body: Object.keys(respuestas).length ? { respuestas } : undefined,
      });
      toast("¡Postulación enviada! Puedes seguir su estado en tu perfil.");
      setConfirm(false);
      reload();
    } catch (e) {
      toast((e as Error).message, "error");
    } finally {
      setSending(false);
    }
  }

  function renderAction() {
    if (op!.mi_postulacion)
      return (
        <div className="space-y-3">
          <Alert tone="green" className="flex items-center gap-2">
            <CheckCircle2 className="h-4 w-4" /> Ya postulaste a este voluntariado
          </Alert>
          <div className="flex items-center justify-between text-sm">
            <span className="text-fg-muted">Estado</span>
            <Badge tone={ESTADO_POSTULACION_TONE[op!.mi_postulacion.estado] ?? "neutral"}>{op!.mi_postulacion.estado}</Badge>
          </div>
          <LinkButton href="/perfil?tab=postulaciones" variant="outline" className="w-full">
            Ver mis postulaciones
          </LinkButton>
        </div>
      );
    if (!abierta) return <Alert tone="amber">Este voluntariado ya no recibe postulaciones.</Alert>;
    if (!user)
      return (
        <div className="space-y-3">
          <LinkButton href={`/login?next=/oportunidades/${op!.id}`} size="lg" className="w-full">
            Inicia sesión para postular
          </LinkButton>
          <p className="text-center text-sm text-fg-muted">
            ¿No tienes cuenta?{" "}
            <Link href="/registro" className="font-semibold text-brand underline-offset-4 hover:underline">
              Regístrate
            </Link>
          </p>
        </div>
      );
    if (user.organizacion)
      return <Alert tone="blue">Las cuentas de organización no pueden postular a voluntariados.</Alert>;
    if (user.rol !== "user")
      return <Alert tone="blue">Solo las cuentas de voluntario pueden postular a voluntariados.</Alert>;
    return (
      <Button size="lg" className="w-full" onClick={() => setConfirm(true)}>
        Postular ahora
      </Button>
    );
  }

  return (
    <>
      {/* Banda de tinta: título, organización y cifras clave */}
      <section className="relative overflow-clip bg-tinta text-papel">
        {op.tiene_imagen && (
          <div aria-hidden className="absolute inset-0">
            {/* eslint-disable-next-line @next/next/no-img-element -- misma imagen ya cargada arriba */}
            <img src={fileUrl.oportunidad(op.id)} alt="" className="h-full w-full scale-125 object-cover opacity-40 blur-3xl saturate-150" />
            <div className="absolute inset-0 bg-tinta/55" />
          </div>
        )}
        <div className="relative mx-auto max-w-7xl px-4 pb-14 pt-8 sm:px-6 lg:px-8 lg:pb-20 lg:pt-10">
          <Entrada>
            <button
              type="button"
              onClick={() => router.back()}
              className="group inline-flex items-center gap-1.5 text-sm font-medium text-papel/70 transition-colors hover:text-papel"
            >
              <ArrowLeft className="h-4 w-4 transition-transform duration-300 ease-[var(--ease-out)] group-hover:-translate-x-1" /> Volver
            </button>
          </Entrada>

          {/* Con foto: texto a la izquierda y foto a la derecha a toda la altura. Sin foto: todo a lo ancho. */}
          <div className="mt-10 grid gap-x-12 gap-y-10 lg:grid-cols-12">
            <div className={cn("flex flex-col gap-10 lg:justify-between", op.tiene_imagen ? "lg:col-span-7" : "lg:col-span-12")}>
              <Entrada retraso={0.05}>
                <div className="flex flex-wrap items-center gap-2">
                  {op.tipo_de_voluntariado && <Badge tone="blue">{op.tipo_de_voluntariado}</Badge>}
                  <DeadlineBadge fecha={op.fecha_limite_postulacion} estado={op.estado} />
                </div>
                <h1 className="mt-5 max-w-[20ch] font-display text-[clamp(2.25rem,1.2rem+3.2vw,4.25rem)] leading-[0.98] tracking-[-0.03em] text-papel [overflow-wrap:anywhere] [text-wrap:balance]">
                  {op.titulo}
                </h1>
                <Link
                  href={`/organizaciones/${op.organizacion_id}`}
                  className="group mt-6 inline-flex max-w-full items-center gap-3 rounded-full bg-papel/8 py-1.5 pl-1.5 pr-4 transition-colors duration-200 hover:bg-papel/14 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ambar"
                >
                  <Avatar name={op.organizacion_nombre} src={op.organizacion_tiene_logo ? fileUrl.logo(op.organizacion_id) : null} size={36} className="ring-papel/20" />
                  <span className="truncate text-sm font-semibold text-papel">{op.organizacion_nombre}</span>
                  <span className="inline-flex shrink-0 items-center gap-1 text-xs text-ambar">
                    Ver organización <ArrowUpRight className="h-3 w-3 transition-transform duration-300 ease-[var(--ease-out)] group-hover:translate-x-0.5 group-hover:-translate-y-0.5" />
                  </span>
                </Link>
              </Entrada>

              <dl
                className={cn(
                  "grid grid-cols-2 gap-x-6 gap-y-7 border-t border-papel/15 pt-8 sm:grid-cols-4",
                  !op.tiene_imagen && "lg:grid-cols-8",
                )}
              >
                <Cifra i={0} label="Dónde" value={ubicacion || "Por definir"} className="col-span-2" />
                <Cifra
                  i={1}
                  label="Fechas"
                  className="col-span-2"
                  value={
                    op.fecha_inicio_voluntariado
                      ? `${formatDate(op.fecha_inicio_voluntariado)}${op.fecha_fin_voluntariado ? ` – ${formatDate(op.fecha_fin_voluntariado)}` : ""}`
                      : "Por definir"
                  }
                />
                <Cifra i={2} label="Postula hasta" value={formatDate(op.fecha_limite_postulacion, "Sin fecha límite")} />
            <Cifra i={3} label="Horas" value={op.horas_voluntariado ? `${op.horas_voluntariado} h` : "Por definir"} />
            <Cifra i={4} label="Cupos" value={op.cupo_maximo ?? "Sin límite"} />
            <Cifra i={5} label="Postulantes" value={`${op.num_postulaciones}${op.meta_postulantes ? ` de ${op.meta_postulantes}` : ""}`} />
              </dl>
            </div>

            {op.tiene_imagen && (
              <Entrada retraso={0.12} className="lg:col-span-5">
                <div className="h-full overflow-hidden rounded-2xl ring-1 ring-papel/10">
                  {/* eslint-disable-next-line @next/next/no-img-element -- imagen de la API/CDN */}
                  <img src={fileUrl.oportunidad(op.id)} alt={`Imagen de ${op.titulo}`} className="aspect-[16/10] h-full w-full object-cover lg:aspect-auto lg:min-h-[26rem]" />
                </div>
              </Entrada>
            )}
          </div>
        </div>
      </section>


      {/* Cuerpo: descripción a la izquierda, acción fija a la derecha */}
      <div className="mx-auto grid max-w-7xl gap-x-8 gap-y-10 px-4 py-14 sm:px-6 lg:grid-cols-12 lg:px-8 lg:py-20">
        <Entrada as="article" retraso={0.25} className="lg:col-span-7">
          <h2 className="text-h2 text-fg">Sobre este voluntariado</h2>
          <Descripcion texto={op.descripcion ?? ""} />
          {user && op.mi_postulacion?.estado === "Seleccionado" && op.mi_postulacion.estado_confirmacion !== "No confirmado" && (
            <AcademiaActividad key={`${user.id}-${op.id}`} id={op.id} />
          )}
        </Entrada>

        <Entrada as="aside" retraso={0.32} className="space-y-6 lg:col-span-4 lg:col-start-9 lg:sticky lg:top-24 lg:self-start">
          <Card className="p-6">
            <h2 className="text-h3 text-fg">¿Te interesa?</h2>
            <div className="mt-4">{renderAction()}</div>
            {avance !== null && (
              <div className="mt-6">
                <div className="flex items-baseline justify-between text-sm">
                  <span className="text-fg-muted">Postulantes</span>
                  <span className="font-semibold tabular-nums text-fg">
                    {op.num_postulaciones} de {op.meta_postulantes}
                  </span>
                </div>
                <div className="mt-2 h-2 overflow-clip rounded-full bg-papel-strong" role="presentation">
                  <div className="barra-avance h-full rounded-full bg-brand" style={{ width: `${Math.round(avance * 100)}%` }} />
                </div>
              </div>
            )}
          </Card>

          {(responsable || op.responsable_email || op.responsable_telefono) && (
            <Card className="p-6">
              <h2 className="text-h3 text-fg">Contacto</h2>
              <div className="mt-4 space-y-3 text-sm text-fg-secondary">
                {responsable && (
                  <p className="flex items-center gap-2.5">
                    <User className="h-4 w-4 text-fg-muted" /> {responsable}
                  </p>
                )}
                {(op.responsable_email_institucional || op.responsable_email) && (
                  <a href={`mailto:${op.responsable_email_institucional || op.responsable_email}`} className="flex items-center gap-2.5 break-all transition-colors hover:text-brand">
                    <Mail className="h-4 w-4 shrink-0 text-fg-muted" /> {op.responsable_email_institucional || op.responsable_email}
                  </a>
                )}
                {op.responsable_telefono && (
                  <a href={`tel:${op.responsable_telefono}`} className="flex items-center gap-2.5 transition-colors hover:text-brand">
                    <Phone className="h-4 w-4 text-fg-muted" /> {op.responsable_telefono}
                  </a>
                )}
              </div>
            </Card>
          )}

          <Link
            href={`/organizaciones/${op.organizacion_id}`}
            className="group flex items-center justify-between gap-4 rounded-2xl bg-brand px-6 py-5 text-white transition-colors duration-200 hover:bg-brand-dark focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ambar"
          >
            <span className="text-sm font-semibold leading-snug">Más voluntariados de {op.organizacion_nombre}</span>
            <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-white/15 transition-transform duration-300 ease-[var(--ease-out)] group-hover:rotate-45">
              <ArrowUpRight className="h-4 w-4" />
            </span>
          </Link>
        </Entrada>
      </div>

      <PostularModal
        open={confirm}
        onClose={() => setConfirm(false)}
        onSubmit={postular}
        loading={sending}
        titulo={op.titulo}
        preguntas={op.preguntas}
      />
    </>
  );
}

/** Confirmación de postulación; si la convocatoria tiene preguntas, se responden aquí antes de enviar. */
function PostularModal({
  open,
  onClose,
  onSubmit,
  loading,
  titulo,
  preguntas,
}: {
  open: boolean;
  onClose: () => void;
  onSubmit: (respuestas: Record<string, string>) => void;
  loading: boolean;
  titulo: string;
  preguntas: PreguntaOportunidad[];
}) {
  const [respuestas, setRespuestas] = useState<Record<string, string>>({});
  const responder = (id: string, valor: string) => setRespuestas((r) => ({ ...r, [id]: valor }));
  const respondida = (q: PreguntaOportunidad) => !!respuestas[q.id]?.trim();
  const faltan = preguntas.filter((q) => q.obligatoria && !respondida(q)).length;

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Confirmar postulación"
      footer={
        <>
          {preguntas.length > 0 && (
            <p aria-live="polite" className="mr-auto self-center text-xs text-fg-secondary tabular-nums">
              {faltan
                ? `Falta${faltan === 1 ? "" : "n"} ${faltan} respuesta${faltan === 1 ? "" : "s"} obligatoria${faltan === 1 ? "" : "s"}`
                : `${preguntas.filter(respondida).length} de ${preguntas.length} respondidas`}
            </p>
          )}
          <Button variant="outline" onClick={onClose}>
            Cancelar
          </Button>
          <Button onClick={() => onSubmit(respuestas)} loading={loading} disabled={faltan > 0}>
            Enviar postulación
          </Button>
        </>
      }
    >
      <p className="text-sm text-fg-secondary [text-wrap:pretty]">
        Vas a postular a <strong className="text-fg">{titulo}</strong>. La organización revisará tu perfil y te notificará por correo.
      </p>
      {preguntas.length > 0 && (
        <section className="mt-5 border-t-[1.5px] border-dashed border-tinta/20 pt-5">
          <h3 className="text-sm font-semibold text-fg">Preguntas de la organización</h3>
          <p className="mt-0.5 text-xs text-fg-secondary">Solo la organización verá tus respuestas.</p>
          <ol className="mt-5 space-y-6">
            {preguntas.map((q) => {
              const varias = q.tipo === "alternativas" && !!q.multiple;
              const opciones = q.tipo === "si_no" ? ["Sí", "No"] : q.opciones;
              const elegidas = (respuestas[q.id] ?? "").split("\n").filter(Boolean);
              // Dos columnas solo si todas las alternativas son cortas; si no, una por fila para leerlas enteras.
              const columnas = q.tipo === "si_no" || opciones.every((o) => o.length <= 26);
              return (
                <li key={q.id}>
                  <fieldset>
                    <legend className="text-sm font-medium text-fg [text-wrap:pretty]">{q.texto}</legend>
                    <p className="mt-0.5 text-xs text-fg-muted">
                      {q.obligatoria ? "Obligatoria" : "Opcional"}
                      {q.tipo !== "texto" && (varias ? " · Puedes marcar varias" : " · Elige una")}
                    </p>
                    <div className="mt-2.5">
                      {q.tipo === "texto" ? (
                        <Textarea
                          aria-label={q.texto}
                          required={q.obligatoria}
                          maxLength={1000}
                          value={respuestas[q.id] ?? ""}
                          onChange={(e) => responder(q.id, e.target.value)}
                          placeholder="Escribe tu respuesta"
                          className="min-h-24"
                        />
                      ) : (
                        <div className={cn("grid gap-2", columnas && "sm:grid-cols-2")}>
                          {opciones.map((op) => (
                            <OpcionRespuesta
                              key={op}
                              tipo={varias ? "checkbox" : "radio"}
                              name={`pregunta-${q.id}`}
                              label={op}
                              checked={varias ? elegidas.includes(op) : respuestas[q.id] === op}
                              onChange={() => {
                                if (!varias) return responder(q.id, op);
                                // Se guardan en el orden de las alternativas, separadas por salto de línea.
                                const next = elegidas.includes(op) ? elegidas.filter((x) => x !== op) : [...elegidas, op];
                                responder(q.id, opciones.filter((o) => next.includes(o)).join("\n"));
                              }}
                              onClick={() => {
                                // Opcional: clic en la opción ya elegida la deselecciona (queda en blanco).
                                if (!varias && !q.obligatoria && respuestas[q.id] === op) responder(q.id, "");
                              }}
                            />
                          ))}
                        </div>
                      )}
                    </div>
                  </fieldset>
                </li>
              );
            })}
          </ol>
        </section>
      )}
    </Modal>
  );
}

/** Alternativa como tarjeta seleccionable; el input nativo (oculto) conserva teclado y lectores de pantalla. */
function OpcionRespuesta({
  tipo,
  name,
  label,
  checked,
  onChange,
  onClick,
}: {
  tipo: "radio" | "checkbox";
  name: string;
  label: string;
  checked: boolean;
  onChange: () => void;
  onClick?: () => void;
}) {
  return (
    <label
      className={cn(
        "flex min-h-11 cursor-pointer items-start gap-3 rounded-md border-[1.5px] px-3.5 py-2.5 text-sm transition-colors duration-150",
        "has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-brand",
        checked ? "border-tinta bg-brand-soft text-fg" : "border-tinta/20 bg-surface text-fg-secondary hover:border-tinta/50 hover:text-fg",
      )}
    >
      <input type={tipo} name={name} checked={checked} onChange={onChange} onClick={onClick} className="sr-only" />
      <span
        aria-hidden
        className={cn(
          "mt-0.5 grid h-4 w-4 shrink-0 place-items-center border-[1.5px] transition-colors duration-150",
          tipo === "radio" ? "rounded-full" : "rounded-[4px]",
          checked ? "border-brand bg-brand text-white" : "border-tinta/40 bg-surface",
        )}
      >
        {checked && (tipo === "radio" ? <span className="h-1.5 w-1.5 rounded-full bg-white" /> : <Check className="h-3 w-3" strokeWidth={3} />)}
      </span>
      <span className="min-w-0 [overflow-wrap:anywhere] [text-wrap:pretty]">{label}</span>
    </label>
  );
}
