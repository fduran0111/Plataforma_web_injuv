export type Rol = "user" | "organizacion" | "admin";

export type CertificadoPersonal = {
  tipo: "antecedentes" | "inhabilidades";
  fecha_emision: string;
  nombre_archivo: string | null;
  subido_en: string;
};

export type Usuario = {
  id: number;
  nombre: string;
  apellido: string;
  email: string;
  rut: string;
  telefono: string;
  region: string;
  ciudad: string;
  comuna: string;
  sexo: string;
  fecha_nacimiento: string | null;
  rol: Rol;
  acerca_de: string;
  horas_voluntariado: number;
  tiene_foto: boolean;
  foto_version: string | null;
  certificados_personales: CertificadoPersonal[];
  created_at: string | null;
  /** `rol`: "admin" = administrador de la organización (todo), "miembro" = solo voluntariados y academia. */
  organizacion: { id: number; nombre: string | null; rol?: "admin" | "miembro" } | null;
};

export type EstadoOportunidad = "activa" | "abierta" | "cerrada";

export type UbicacionOportunidad = {
  region: string;
  /** Provincia (el campo en la BD/API sigue llamándose `ciudad`). */
  ciudad: string;
  comuna: string;
};

export type TipoPregunta = "si_no" | "alternativas" | "texto";

export type PreguntaOportunidad = {
  id: string;
  texto: string;
  tipo: TipoPregunta;
  opciones: string[];
  /** Solo en "alternativas": se pueden marcar varias (la respuesta las separa con salto de línea). */
  multiple?: boolean;
  obligatoria: boolean;
};

export type Oportunidad = {
  id: number;
  titulo: string;
  descripcion: string;
  organizacion_id: number;
  organizacion_nombre: string;
  organizacion_tiene_logo: boolean;
  meta_postulantes: number | null;
  cupo_maximo: number | null;
  fecha_limite_postulacion: string | null;
  fecha_inicio_voluntariado: string | null;
  fecha_fin_voluntariado: string | null;
  horas_voluntariado: number | null;
  estado: EstadoOportunidad;
  responsable_nombre: string;
  responsable_apellido: string;
  responsable_email: string;
  responsable_email_institucional: string;
  responsable_telefono: string;
  region: string;
  ciudad: string;
  comuna: string;
  /** Todas las ubicaciones del voluntariado (la primera es la principal, igual a region/ciudad/comuna). */
  ubicaciones: UbicacionOportunidad[];
  tiene_imagen: boolean;
  /** Preguntas que el postulante responde al postular. */
  preguntas: PreguntaOportunidad[];
  tipo_de_voluntariado: string;
  /** Integrantes de la organización a cargo (pueden gestionar el voluntariado y sus postulantes). */
  encargados_ids: number[];
  num_postulaciones: number;
  created_at: string | null;
  mi_postulacion?: { id: number; estado: string; estado_confirmacion?: string | null } | null;
  /** Solo en GET /oportunidades/mias: si la cuenta puede gestionar ese voluntariado. */
  puede_gestionar?: boolean;
};

export type Asistencia = "SI" | "No" | "No aplica";

export type PostulacionBase = {
  id: number;
  usuario_id: number;
  oportunidad_id: number;
  estado: string;
  estado_confirmacion: string;
  motivo_no_seleccion: string;
  motivo_no_seleccion_otro: string;
  asistencia_capacitacion: Asistencia;
  asistencia_actividad: Asistencia;
  /** Solo lectura: días con asistencia registrada dentro del período (lo toma la app). */
  dias_asistidos?: number;
  dias_con_lista?: number;
  horas_voluntariado: number;
  tiene_certificado: boolean;
  /** Respuestas a las preguntas de la convocatoria: { idPregunta: respuesta }. */
  respuestas: Record<string, string>;
  resena_org: string;
  resena_org_publica: boolean;
  calificacion_org: number | null;
  resena_usuario: string;
  calificacion_usuario: number | null;
  resena_usuario_publica: boolean;
  created_at: string | null;
  updated_at: string | null;
};

/** Banderas de etapa que la API agrega en las vistas del voluntario y de la organización. */
export type CicloPostulacion = {
  /** Retiró la postulación o, siendo seleccionado, indicó que no participará. */
  rechazo_participacion: boolean;
  voluntariado_terminado: boolean;
  /** Seleccionado que participa y voluntariado terminado: se habilitan certificado y evaluaciones. */
  puede_certificar_y_evaluar: boolean;
};

export type PostulacionUsuario = PostulacionBase & CicloPostulacion & {
  oportunidad_titulo: string;
  oportunidad_estado: string;
  organizacion_id: number | null;
  organizacion_nombre: string;
};

export type Postulante = PostulacionBase & CicloPostulacion & {
  /** El postulante también es tutor/encargado del voluntariado: se muestra aparte y no cuenta en los totales. */
  es_encargado: boolean;
  usuario_nombre: string;
  usuario_email: string;
  usuario_telefono: string;
  usuario_region: string;
  usuario_comuna: string;
  usuario_sexo: string;
  usuario_rut: string;
  usuario_edad: number | null;
  usuario_tiene_foto: boolean;
};

export type Certificacion = { nombre: string; archivo: string; subido_en: string | null };

export type Organizacion = {
  id: number;
  nombre: string;
  siglas_nombre: string;
  rut?: string;
  email_contacto: string;
  telefono_contacto: string;
  region: string;
  ciudad: string;
  comuna: string;
  descripcion: string;
  descripcion_breve: string;
  area_trabajo: string;
  tipo_org: string;
  sitio_web: string;
  redes_sociales: string[];
  experiencia_anios: number | null;
  voluntarios_anuales: string;
  certificacion: Certificacion[];
  fecha_creacion: string | null;
  tiene_logo: boolean;
  logo_version: string | null;
  tiene_banner: boolean;
  banner_version: string | null;
  tiene_plantilla_certificado: boolean;
  plantilla_certificado_version: string | null;
  created_at: string | null;
  num_oportunidades?: number;
  total_postulaciones?: number;
  calificacion_promedio?: number | null;
  admin_nombre?: string | null;
  admin_email?: string | null;
};

export type ResenaOrganizacion = {
  postulacion_id: number;
  oportunidad_id: number;
  oportunidad_titulo: string;
  usuario_nombre: string;
  resena: string;
  calificacion: number | null;
  es_publica: boolean;
  fecha: string | null;
  reporte_pendiente?: boolean;
};

export type ResenaPublica = {
  postulacion_id: number;
  usuario_id: number;
  usuario_nombre: string;
  usuario_tiene_foto: boolean;
  oportunidad_titulo: string;
  organizacion_id: number;
  organizacion_nombre: string;
  resena: string;
  calificacion: number | null;
  fecha: string | null;
};

export type Noticia = {
  principal: boolean;
  foco_x: number | null;
  foco_y: number | null;
  id: number;
  titulo: string;
  contenido: string;
  resumen: string;
  estado: "activa" | "inactiva" | "borrador";
  autor_id: number | null;
  autor_nombre: string;
  imagen: string | null;
  fecha_publicacion: string | null;
  created_at: string | null;
  updated_at: string | null;
};

export type Documento = {
  oportunidad_titulo?: string | null;
  motivo_rechazo?: string | null;
  oportunidad_id?: number | null;
  id: number;
  seccion: "biblioteca" | "academia";
  nombre_archivo: string;
  archivo_mime: string | null;
  archivo_tamano_bytes: number | null;
  autor: string;
  descripcion: string;
  fecha_edicion: string | null;
  created_at: string | null;
  organizacion_id: number | null;
  organizacion_nombre?: string;
  tematica_id?: number | null;
  tematica_nombre?: string | null;
  estado?: "pendiente" | "aprobado" | "rechazado";
  categoria?: string | null;
};

export type Tematica = { id: number; nombre: string };

export type Solicitud = {
  id: number;
  nombre: string;
  rut: string;
  email_contacto: string;
  fecha_creacion: string | null;
  region: string;
  ciudad: string;
  comuna: string;
  descripcion: string;
  sitio_web: string;
  redes_sociales: string[];
  estado: "pendiente" | "aprobada" | "rechazada";
  comentario_revision: string;
  id_usuario_org: number;
  usuario_nombre: string;
  usuario_email: string;
  revisado_por: string;
  created_at: string | null;
  reviewed_at: string | null;
};

export type Serie = { label: string; cantidad: number }[];

export type EstadisticasAdmin = {
  resumen: Record<string, number>;
  anio: number;
  /** El año actual más los años que tienen registros, de más nuevo a más antiguo. */
  anios: number[];
  /** Mes pedido (1-12). Con mes, las tres series `*_por_mes` traen un valor por día. */
  mes: number | null;
  /** Filtros aplicados a todo salvo `resumen` (nombre de la región y de la organización). */
  filtros: { region: string | null; organizacion: string | null };
  /** `null` al filtrar por organización: los usuarios no pertenecen a una. */
  usuarios_por_mes: Serie | null;
  oportunidades_por_mes: Serie;
  postulaciones_por_mes: Serie;
  oportunidades_por_area: Serie;
  postulaciones_por_estado: Serie;
  oportunidades_por_organizacion: Serie;
};

/** Ficha completa del postulante que ve la organización (GET /postulaciones/{id}/ficha). */
export type FichaPostulante = {
  nombre: string;
  email: string;
  telefono: string;
  region: string;
  ciudad: string;
  comuna: string;
  sexo: string;
  fecha_nacimiento: string | null;
  edad: number | null;
  rut: string;
  tiene_foto: boolean;
  certificados: { tipo: string; fecha_emision: string | null; nombre_archivo: string | null; subido_en: string | null }[];
};

export type ResenaAdmin = PostulacionBase & {
  oportunidad_titulo: string;
  organizacion_id: number | null;
  organizacion_nombre: string;
  usuario_nombre: string;
  usuario_email: string;
  reportes: { id: number; motivo: string; detalle: string | null; reportado_por_nombre: string; created_at: string }[];
};

export type ReporteCerradoOrg = {
  id: number;
  estado: "resuelto" | "descartado";
  motivo: string;
  detalle: string | null;
  resuelto_at: string | null;
  voluntario_nombre: string;
  oportunidad_titulo: string;
};

export type ReporteCerrado = {
  id: number;
  estado: "resuelto" | "descartado";
  motivo: string;
  detalle: string | null;
  created_at: string | null;
  resuelto_at: string | null;
  reportado_por_nombre: string;
  voluntario_nombre: string;
  organizacion_nombre: string;
  oportunidad_titulo: string;
};

export type PortadaConfig = {
  etiqueta: string | null;
  titulo_linea1: string | null;
  titulo_linea2: string | null;
  titulo_resaltado: string | null;
  subtitulo: string | null;
  aviso_activo: boolean;
  aviso_texto: string | null;
  aviso_enlace: string | null;
  acceso_titulo?: string | null;
  acceso_subtitulo?: string | null;
  acceso_cita?: string | null;
};

export type PortadaFoto = { id: number; archivo: string; alt: string; activa?: boolean; orden?: number; archivo_original?: string | null };

export type PortadaPublica = { config: PortadaConfig; fotos: { inicio: PortadaFoto[]; galeria: PortadaFoto[]; acceso?: PortadaFoto[] } };
export type PortadaAdmin = PortadaPublica;
export type PortadaResenasAdmin = { seleccionadas: number[]; resenas: ResenaPublica[] };

export type Notificacion = {
  id: number;
  tipo: string;
  titulo: string;
  texto: string | null;
  enlace: string | null;
  leida: boolean;
  created_at: string | null;
};

export type NotificacionesResp = { items: Notificacion[]; no_leidas: number };
