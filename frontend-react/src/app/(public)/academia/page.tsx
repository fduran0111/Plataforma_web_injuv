import { redirect } from "next/navigation";

export default function AcademiaPage() {
  redirect("/perfil?tab=postulaciones");
}
