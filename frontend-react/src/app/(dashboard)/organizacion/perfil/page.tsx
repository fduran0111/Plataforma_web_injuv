"use client";

import { Award, Camera, Download, Expand, FileCheck2, ImageIcon, Plus, Trash2, Upload } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Alert, Avatar, Badge, Button, Card, ErrorState, Field, Input, Select, Spinner, Textarea } from "@/components/ui";
import UbicacionFields from "@/components/UbicacionFields";
import { enlaceSocial } from "@/components/organizacion/RedesSociales";
import RecortarFoto from "@/components/perfil/RecortarFoto";
import { apiBlob, apiFetch, downloadFile, fileUrl } from "@/lib/api";
import { AREAS_VOLUNTARIADO } from "@/lib/constants";
import type { Organizacion } from "@/lib/types";
import { useApi } from "@/hooks/useApi";
import { useToast } from "@/providers/ToastProvider";

const TIPOS_ORG = ["Fundación", "Corporación", "ONG", "Municipalidad", "Universidad", "Colegio", "Comunidad", "Otra"];

const REDES = { Instagram: "instagram.com", Facebook: "facebook.com", X: "x.com" } as const;
type Red = keyof typeof REDES;
const nombresRed = Object.keys(REDES) as Red[];

function separarRedes(urls: string[]) {
  const campos = { Instagram: "", Facebook: "", X: "" };
  const otras: string[] = [];
  for (const url of urls) {
    const nombre = enlaceSocial(url)?.nombre;
    const red = nombresRed.find(r => r === nombre);
    if (red && !campos[red]) campos[red] = url;
    else otras.push(url);
  }
  return { campos, otras };
}

export default function PerfilOrgPage() {
  const { data: org, loading, error, reload, setData } = useApi<Organizacion>("/organizaciones/mia");
  if (loading && !org) return <Spinner />;
  if (error || !org) return <ErrorState message={error ?? "No se pudo cargar"} onRetry={reload} />;
  return <Editor org={org} onSaved={setData} />;
}

function Editor({ org, onSaved }: { org: Organizacion; onSaved: (o: Organizacion) => void }) {
  const toast = useToast();
  const [form, setForm] = useState<Organizacion>(org);
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const logoRef = useRef<HTMLInputElement>(null);
  const bannerRef = useRef<HTMLInputElement>(null);
  const [bannerPorRecortar, setBannerPorRecortar] = useState<File | null>(null);
  const [subiendoBanner, setSubiendoBanner] = useState(false);
  const certRef = useRef<HTMLInputElement>(null);
  const [certNombre, setCertNombre] = useState("");
  const [uploading, setUploading] = useState(false);
  const [deletingCert, setDeletingCert] = useState<string | null>(null);
  const [redes, setRedes] = useState(() => separarRedes(org.redes_sociales));
  const plantillaRef = useRef<HTMLInputElement>(null);
  const [plantillaBusy, setPlantillaBusy] = useState(false);
  const [descargandoEstandar, setDescargandoEstandar] = useState(false);
  const [plantillaPreview, setPlantillaPreview] = useState<string | null>(null);
  const [plantillaPdf, setPlantillaPdf] = useState<string | null>(null);

  useEffect(() => {
    const urls: string[] = [];
    let vivo = true;
    const cargar = async () => {
      if (!form.tiene_plantilla_certificado) return;
      try {
        const [png, pdf] = await Promise.all([
          apiBlob("/organizaciones/mia/plantilla-certificado/vista-previa.png"),
          apiBlob("/organizaciones/mia/plantilla-certificado/vista-previa"),
        ]);
        if (!vivo) return;
        const urlPng = URL.createObjectURL(png);
        const urlPdf = URL.createObjectURL(pdf);
        urls.push(urlPng, urlPdf);
        setPlantillaPreview(urlPng);
        setPlantillaPdf(urlPdf);
      } catch {
        /* sin vista previa */
      }
    };
    cargar();
    return () => {
      vivo = false;
      for (const u of urls) URL.revokeObjectURL(u);
    };
  }, [form.tiene_plantilla_certificado, form.plantilla_certificado_version]);

  const set = (k: keyof Organizacion) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) =>
    setForm((f) => (f ? { ...f, [k]: e.target.value } : f));

  async function guardar(e: React.FormEvent) {
    e.preventDefault();
    setFormError(null);
    setSaving(true);
    try {
      const f = form!;
      const updated = await apiFetch<Organizacion>("/organizaciones/mia", {
        method: "PUT",
        body: {
          nombre: f.nombre,
          siglas_nombre: f.siglas_nombre || null,
          email_contacto: f.email_contacto || null,
          telefono_contacto: f.telefono_contacto || null,
          region: f.region || null,
          ciudad: f.ciudad || null,
          comuna: f.comuna || null,
          descripcion: f.descripcion || null,
          descripcion_breve: f.descripcion_breve || null,
          area_trabajo: f.area_trabajo || null,
          tipo_org: f.tipo_org || null,
          sitio_web: f.sitio_web || null,
          redes_sociales: [...nombresRed.map(r => redes.campos[r].trim()).filter(Boolean), ...redes.otras],
          experiencia_anios: f.experiencia_anios,
          voluntarios_anuales: f.voluntarios_anuales || null,
        },
      });
      onSaved(updated);
      setForm(updated);
      setRedes(separarRedes(updated.redes_sociales));
      toast("Perfil actualizado");
    } catch (err) {
      setFormError((err as Error).message);
    } finally {
      setSaving(false);
    }
  }

  const [porRecortar, setPorRecortar] = useState<File | null>(null);

  function elegirLogo(file: File | undefined) {
    if (!file) return;
    if (!file.type.startsWith("image/") || file.size > 5 * 1024 * 1024) {
      toast("JPG o PNG, máx. 5 MB", "error");
      return;
    }
    setPorRecortar(file);
    if (logoRef.current) logoRef.current.value = "";
  }

  async function subirLogo(file: File | undefined) {
    if (!file) return;
    setUploading(true);
    try {
      const body = new FormData();
      body.append("imagen", file);
      const updated = await apiFetch<Organizacion>("/organizaciones/mia/logo", { method: "POST", body });
      onSaved(updated);
      setForm(updated);
      toast("Logo actualizado");
    } catch (e) {
      toast((e as Error).message, "error");
    } finally {
      setUploading(false);
      if (logoRef.current) logoRef.current.value = "";
    }
  }

  async function eliminarLogo() {
    setUploading(true);
    try {
      const updated = await apiFetch<Organizacion>("/organizaciones/mia/logo", { method: "DELETE" });
      onSaved(updated);
      setForm(updated);
      toast("Logo eliminado");
    } catch (e) {
      toast((e as Error).message, "error");
    } finally {
      setUploading(false);
    }
  }

  function elegirBanner(file: File | undefined) {
    if (bannerRef.current) bannerRef.current.value = "";
    if (!file) return;
    if (!file.type.startsWith("image/") || file.size > 15 * 1024 * 1024) {
      toast("JPG o PNG, máx. 15 MB", "error");
      return;
    }
    setBannerPorRecortar(file);
  }

  async function cambiarBanner(file: File | null) {
    setSubiendoBanner(true);
    try {
      let updated: Organizacion;
      if (file) {
        const body = new FormData();
        body.append("imagen", file);
        updated = await apiFetch<Organizacion>("/organizaciones/mia/banner", { method: "POST", body });
      } else {
        updated = await apiFetch<Organizacion>("/organizaciones/mia/banner", { method: "DELETE" });
      }
      onSaved(updated);
      setForm(updated);
      toast(file ? "Foto de portada actualizada" : "Foto de portada eliminada");
    } catch (e) {
      toast((e as Error).message, "error");
    } finally {
      setSubiendoBanner(false);
    }
  }

  async function subirCertificacion(file: File | undefined) {
    if (!file) return;
    if (certNombre.trim().length < 2) return toast("Indica el nombre del documento", "info");
    setUploading(true);
    try {
      const body = new FormData();
      body.append("nombre", certNombre.trim());
      body.append("archivo", file);
      const updated = await apiFetch<Organizacion>("/organizaciones/mia/certificaciones", { method: "POST", body });
      onSaved(updated);
      setForm(updated);
      setCertNombre("");
      toast("Certificación subida");
    } catch (e) {
      toast((e as Error).message, "error");
    } finally {
      setUploading(false);
      if (certRef.current) certRef.current.value = "";
    }
  }

  async function subirPlantilla(file: File | undefined) {
    if (plantillaRef.current) plantillaRef.current.value = "";
    if (!file) return;
    if (!file.name.toLowerCase().endsWith(".pdf") || file.size > 10 * 1024 * 1024) {
      toast("Solo PDF, máx. 10 MB", "error");
      return;
    }
    setPlantillaBusy(true);
    try {
      const body = new FormData();
      body.append("archivo", file);
      const updated = await apiFetch<Organizacion>("/organizaciones/mia/plantilla-certificado", { method: "POST", body });
      onSaved(updated);
      setForm(updated);
      toast("Plantilla de certificado actualizada");
    } catch (e) {
      toast((e as Error).message, "error");
    } finally {
      setPlantillaBusy(false);
    }
  }

  async function eliminarPlantilla() {
    setPlantillaBusy(true);
    try {
      const updated = await apiFetch<Organizacion>("/organizaciones/mia/plantilla-certificado", { method: "DELETE" });
      onSaved(updated);
      setForm(updated);
      toast("Plantilla eliminada: se usará el certificado estándar INJUV");
    } catch (e) {
      toast((e as Error).message, "error");
    } finally {
      setPlantillaBusy(false);
    }
  }

  async function eliminarCertificacion(archivo: string) {
    setDeletingCert(archivo);
    try {
      const updated = await apiFetch<Organizacion>(`/organizaciones/mia/certificaciones/${encodeURIComponent(archivo)}`, { method: "DELETE" });
      onSaved(updated);
      setForm(updated);
    } catch (e) {
      toast((e as Error).message, "error");
    } finally {
      setDeletingCert(null);
    }
  }

  return (
    <>
      <form onSubmit={guardar} className="grid gap-6 lg:grid-cols-[300px_1fr]">
        <div className="space-y-6">
          <Card className="overflow-hidden text-center">
            <div className="group relative aspect-[2/1] bg-tinta">
              {form.tiene_banner ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img src={fileUrl.banner(form.id, form.banner_version)} alt="Foto de portada actual" className="h-full w-full object-cover" />
              ) : (
                <div className="flex h-full items-center justify-center gap-2 pb-10 text-xs text-papel/60 transition-opacity duration-200 group-hover:opacity-0">
                  <ImageIcon className="h-4 w-4" /> Sin foto de portada
                </div>
              )}
              <input ref={bannerRef} type="file" accept="image/*" className="hidden" onChange={(e) => elegirBanner(e.target.files?.[0])} />
              <button
                type="button"
                disabled={subiendoBanner}
                onClick={() => bannerRef.current?.click()}
                className={`absolute inset-0 flex items-center justify-center gap-2 bg-tinta/60 pb-10 text-sm font-semibold text-papel outline-none transition-opacity duration-200 ease-[var(--ease-out)] focus-visible:opacity-100 group-hover:opacity-100 [@media(hover:none)]:opacity-100 ${subiendoBanner ? "opacity-100" : "opacity-0"}`}
              >
                <Camera className="h-4 w-4" /> {subiendoBanner ? "Subiendo…" : form.tiene_banner ? "Cambiar portada" : "Subir portada"}
              </button>
              {form.tiene_banner && !subiendoBanner && (
                <button
                  type="button"
                  aria-label="Quitar foto de portada"
                  title="Quitar foto de portada"
                  onClick={() => cambiarBanner(null)}
                  className="absolute right-2 top-2 grid h-8 w-8 place-items-center rounded-full bg-tinta/70 text-papel opacity-0 outline-none transition-[opacity,background-color] duration-200 ease-[var(--ease-out)] hover:bg-brand-red focus-visible:opacity-100 group-hover:opacity-100 [@media(hover:none)]:opacity-100"
                >
                  <Trash2 className="h-4 w-4" />
                </button>
              )}
            </div>
            <div className="px-6 pb-6">
              <div className="group/logo relative mx-auto -mt-[52px] w-fit">
                <Avatar name={form.nombre} src={form.tiene_logo ? fileUrl.logo(form.id, form.logo_version) : null} size={104} className="ring-4 ring-surface" />
                <input ref={logoRef} type="file" accept="image/*" className="hidden" onChange={(e) => elegirLogo(e.target.files?.[0])} />
                <button
                  type="button"
                  disabled={uploading}
                  onClick={() => logoRef.current?.click()}
                  className={`absolute inset-0 flex flex-col items-center justify-center gap-1 rounded-full bg-tinta/85 backdrop-blur-[2px] text-xs font-semibold text-papel outline-none ring-4 ring-surface transition-opacity duration-200 ease-[var(--ease-out)] focus-visible:opacity-100 group-hover/logo:opacity-100 [@media(hover:none)]:opacity-100 ${uploading ? "opacity-100" : "opacity-0"}`}
                >
                  <Camera className="h-4 w-4" /> {uploading ? "Subiendo…" : form.tiene_logo ? "Cambiar logo" : "Subir logo"}
                </button>
                {form.tiene_logo && !uploading && (
                  <button
                    type="button"
                    aria-label="Quitar logo"
                    title="Quitar logo"
                    onClick={eliminarLogo}
                    className="absolute -right-1 bottom-0 grid h-8 w-8 place-items-center rounded-full bg-tinta text-papel opacity-0 outline-none ring-2 ring-surface transition-[opacity,background-color] duration-200 ease-[var(--ease-out)] hover:bg-brand-red focus-visible:opacity-100 group-hover/logo:opacity-100 [@media(hover:none)]:opacity-100"
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                )}
              </div>
              <RecortarFoto file={porRecortar} titulo="Ajusta el logo" formato="image/png" onCancel={() => setPorRecortar(null)} onConfirm={async (f) => { await subirLogo(f); setPorRecortar(null); }} />
              <RecortarFoto
                file={bannerPorRecortar}
                titulo="Encuadra la foto de portada"
                mascara="rect"
                formato="image/jpeg"
                aspecto={2}
                anchoSalida={2000}
                descripcion="El nombre y las cifras van sobre la parte de abajo: deja lo importante de la foto arriba o al centro."
                onCancel={() => setBannerPorRecortar(null)}
                onConfirm={async (f) => {
                  setBannerPorRecortar(null);
                  await cambiarBanner(f);
                }}
              />
              <p className="mt-4 text-xs text-fg-muted">Pasa el mouse sobre la portada o el logo para cambiarlos. La portada se muestra de fondo en tu página pública.</p>
            </div>
          </Card>
          <Card className="p-6">
            <h3 className="font-semibold text-fg">Certificaciones</h3>
            <p className="mt-1 text-xs text-fg-muted">Documentos de respaldo visibles en tu perfil público.</p>
            <ul className="mt-4 space-y-2">
              {form.certificacion.map((c) => (
                <li key={c.archivo} className="flex items-center justify-between gap-2 rounded-lg bg-page px-3 py-2 text-sm">
                  <a href={fileUrl.certificacionOrg(form.id, c.archivo)} className="flex min-w-0 items-center gap-2 truncate text-fg-secondary hover:text-brand">
                    <Award className="h-4 w-4 shrink-0 text-amber-500" />
                    <span className="truncate">{c.nombre}</span>
                  </a>
                  <button type="button" aria-label="Eliminar" onClick={() => eliminarCertificacion(c.archivo)} className="text-fg-muted hover:text-red-600">
                    {deletingCert === c.archivo ? "…" : <Trash2 className="h-4 w-4" />}
                  </button>
                </li>
              ))}
              {!form.certificacion.length && <p className="text-sm text-fg-muted">Aún no hay certificaciones.</p>}
            </ul>
            <div className="mt-4 space-y-2">
              <Input placeholder="Nombre del documento" value={certNombre} onChange={(e) => setCertNombre(e.target.value)} />
              <input ref={certRef} type="file" accept=".pdf,.jpg,.jpeg,.png" className="hidden" onChange={(e) => subirCertificacion(e.target.files?.[0])} />
              <Button size="sm" variant="outline" loading={uploading} onClick={() => certRef.current?.click()}>
                <Plus className="h-4 w-4" /> Subir certificación
              </Button>
            </div>
          </Card>
          <Card className="p-6">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div>
                <h3 className="font-semibold text-fg">Certificado de participación</h3>
                <p className="mt-1 text-xs text-fg-muted">El diseño del PDF que recibe cada voluntario al terminar.</p>
              </div>
              {form.tiene_plantilla_certificado && <Badge tone="blue">Plantilla propia</Badge>}
              <Button size="sm" variant="outline" loading={descargandoEstandar}
                aria-label="Descargar muestra del certificado estándar INJUV en PDF"
                onClick={async () => {
                  setDescargandoEstandar(true);
                  try {
                    await downloadFile("/organizaciones/mia/plantilla-certificado/estandar", "plantilla_estandar_injuv.pdf");
                  } catch (err) {
                    toast((err as Error).message, "error");
                  } finally {
                    setDescargandoEstandar(false);
                  }
                }}>
                <Download className="size-4" /> Estándar INJUV
              </Button>
            </div>
            {form.tiene_plantilla_certificado ? (
              <>
                <div className="group/previa recorte relative mt-4 aspect-[297/210] border-[1.5px] border-tinta/15 bg-tinta/5">
                  {plantillaPreview ? (
                    <>
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      <img src={plantillaPreview} alt="Vista previa del certificado con tu plantilla" className="h-full w-full object-contain" />
                      <button
                        type="button"
                        onClick={() => plantillaPdf && window.open(plantillaPdf, "_blank", "noopener")}
                        className="absolute inset-0 flex items-center justify-center gap-2 bg-tinta/60 text-sm font-semibold text-papel opacity-0 outline-none transition-opacity duration-200 ease-[var(--ease-out)] hover:opacity-100 focus-visible:opacity-100 [@media(hover:none)]:opacity-100"
                      >
                        <Expand className="h-4 w-4" /> Ver más de cerca
                      </button>
                    </>
                  ) : (
                    <div className="flex h-full items-center justify-center gap-2 text-xs text-fg-muted">
                      <Spinner /> Cargando vista previa…
                    </div>
                  )}
                </div>
                <p className="mt-2 text-xs text-fg-muted">Vista previa con datos de ejemplo. Así quedará el certificado de cada voluntario.</p>
              </>
            ) : (
              <div className="mt-4 rounded-lg bg-page p-4 text-xs leading-relaxed text-fg-secondary">
                <p className="mb-2 font-semibold text-fg">Especificaciones de la plantilla</p>
                <ul className="list-disc space-y-1 pl-4">
                  <li><strong>PDF</strong> de una página, máximo 10 MB.</li>
                  <li>Hoja <strong>horizontal</strong> (A4 o carta apaisada).</li>
                  <li>Diseño completo: logo, marco, firmas y textos fijos de tu organización.</li>
                  <li><strong>Deja libre la zona central</strong> (del 40% al 70% del alto): ahí la plataforma estampa el nombre del voluntario, su RUT, el voluntariado y las horas.</li>
                </ul>
              </div>
            )}
            <div className="mt-4 flex flex-wrap gap-2">
              <input ref={plantillaRef} type="file" accept="application/pdf" className="hidden" onChange={(e) => subirPlantilla(e.target.files?.[0])} />
              <Button size="sm" variant="secondary" loading={plantillaBusy} onClick={() => plantillaRef.current?.click()}>
                <Upload className="h-4 w-4" /> {form.tiene_plantilla_certificado ? "Cambiar plantilla" : "Subir plantilla PDF"}
              </Button>
              {form.tiene_plantilla_certificado && (
                <Button size="sm" variant="ghost" loading={plantillaBusy} onClick={eliminarPlantilla}>
                  <Trash2 className="h-4 w-4" /> Quitar
                </Button>
              )}
            </div>
            {!form.tiene_plantilla_certificado && (
              <p className="mt-3 flex items-start gap-1.5 text-xs text-fg-muted">
                <FileCheck2 className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                Sin plantilla, al emitir se usa el certificado estándar INJUV. En la ficha de cada postulante también puedes subir un PDF puntual.
              </p>
            )}
          </Card>
        </div>

        <Card className="h-fit p-6 sm:p-8">
          <h2 className="font-semibold text-fg">Datos de la organización</h2>
          <div className="mt-5 grid gap-4 sm:grid-cols-2">
            {formError && <Alert className="sm:col-span-2">{formError}</Alert>}
            <Field label="Nombre" required className="sm:col-span-2">
              {(id) => <Input id={id} required maxLength={100} value={form.nombre} onChange={set("nombre")} />}
            </Field>
            <Field label="Siglas">
              {(id) => <Input id={id} maxLength={100} value={form.siglas_nombre} onChange={set("siglas_nombre")} />}
            </Field>
            <Field label="Tipo de organización">
              {(id) => <Select id={id} value={form.tipo_org} onChange={set("tipo_org")} options={TIPOS_ORG} placeholder="Selecciona" />}
            </Field>
            <Field label="Área de trabajo">
              {(id) => <Select id={id} value={form.area_trabajo} onChange={set("area_trabajo")} options={AREAS_VOLUNTARIADO} placeholder="Selecciona" />}
            </Field>
            <Field label="Años de experiencia">
              {(id) => <Input id={id} type="number" min={0} max={200} value={form.experiencia_anios ?? ""} onChange={(e) => setForm((f) => f && { ...f, experiencia_anios: e.target.value ? Number(e.target.value) : null })} />}
            </Field>
            <Field label="Correo de contacto" hint="Aquí te llegan las respuestas de los voluntarios a los correos que envías desde la plataforma">
              {(id) => <Input id={id} type="email" value={form.email_contacto} onChange={set("email_contacto")} />}
            </Field>
            <Field label="Teléfono de contacto">
              {(id) => <Input id={id} type="tel" value={form.telefono_contacto} onChange={set("telefono_contacto")} />}
            </Field>
            <UbicacionFields
              region={form.region}
              ciudad={form.ciudad}
              comuna={form.comuna}
              onChange={(patch) => setForm((f) => f && { ...f, ...patch })}
            />
            <Field label="Voluntarios por año">
              {(id) => <Input id={id} placeholder="Ej: 50-100" value={form.voluntarios_anuales} onChange={set("voluntarios_anuales")} />}
            </Field>
            <Field label="Sitio web">
              {(id) => <Input id={id} type="url" placeholder="https://…" value={form.sitio_web} onChange={set("sitio_web")} />}
            </Field>
            <Field label="Descripción breve" hint="Se muestra en el directorio (máx. 500)" className="sm:col-span-2">
              {(id) => <Textarea id={id} maxLength={500} value={form.descripcion_breve} onChange={set("descripcion_breve")} className="min-h-20" />}
            </Field>
            <Field label="Descripción completa" className="sm:col-span-2">
              {(id) => <Textarea id={id} maxLength={5000} value={form.descripcion} onChange={set("descripcion")} />}
            </Field>
            <fieldset disabled={saving} className="min-w-0 sm:col-span-2">
              <legend className="font-semibold text-fg">Redes sociales</legend>
              <p className="mt-1 text-sm text-fg-muted">Deja vacías las redes que no quieras mostrar en el perfil público.</p>
              <div className="mt-4 grid gap-4 lg:grid-cols-3">
                {nombresRed.map(red => (
                  <Field key={red} label={red}>
                    {id => <Input id={id} inputMode="url" autoCapitalize="none" spellCheck={false}
                      placeholder={`${REDES[red]}/tuorganizacion`} value={redes.campos[red]}
                      onChange={e => {
                        const valor = e.currentTarget.value;
                        e.currentTarget.setCustomValidity(valor.trim() && enlaceSocial(valor)?.nombre !== red ? `Ingresa un enlace de ${red}.` : "");
                        setRedes(prev => ({ ...prev, campos: { ...prev.campos, [red]: valor } }));
                      }} />}
                  </Field>
                ))}
              </div>
              {!!redes.otras.length && <div className="mt-4 flex flex-wrap items-center gap-2">
                <span className="text-sm text-fg-secondary">Otros enlaces guardados</span>
                {redes.otras.map((r, i) => (
                  <span key={`${i}-${r}`} className="inline-flex items-center gap-2 rounded-full bg-page px-3 py-1.5 text-xs text-fg-secondary">
                    <span className="max-w-56 truncate">{r}</span>
                    <button
                      type="button"
                      aria-label={`Quitar ${r}`}
                      onClick={() => setRedes(prev => ({ ...prev, otras: prev.otras.filter((_, j) => j !== i) }))}
                      className="text-fg-muted hover:text-red-600"
                    >
                      ×
                    </button>
                  </span>
                ))}
              </div>}
            </fieldset>
            <div className="sm:col-span-2">
              <Button type="submit" loading={saving}>
                Guardar cambios
              </Button>
            </div>
          </div>
        </Card>
      </form>

    </>
  );
}
