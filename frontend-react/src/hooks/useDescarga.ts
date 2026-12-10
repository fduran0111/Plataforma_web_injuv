"use client";

import { useCallback } from "react";
import { downloadFile } from "@/lib/api";
import { useToast } from "@/providers/ToastProvider";

/** `downloadFile` que avisa con un toast si la descarga falla (p. ej. archivo inexistente). */
export function useDescarga() {
  const toast = useToast();
  return useCallback(
    (path: string, fallbackName?: string) =>
      downloadFile(path, fallbackName).catch((e: Error) => toast(e.message || "No se pudo descargar el archivo", "error")),
    [toast],
  );
}
