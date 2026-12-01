"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { apiPagina } from "@/lib/api";

type Estado<T> = { data: T[] | undefined; total: number; error: string | null; loading: boolean; cargandoMas: boolean };

/**
 * Listado paginado en el servidor (`limite` y `desde`; el total llega en `X-Total-Count`).
 * - Por defecto muestra solo la página `desde`.
 * - Con `acumular`, `verMas()` agrega el tramo siguiente a lo ya cargado.
 */
export function useListado<T extends { id: number }>(path: string, tamano: number, desde = 0, acumular = false) {
  const [state, setState] = useState<Estado<T>>({ data: undefined, total: 0, error: null, loading: true, cargandoMas: false });
  const clave = `${path}|${tamano}|${desde}`;
  const actual = useRef(clave);

  const cargar = useCallback(
    async (inicio: number, sumar: boolean) => {
      actual.current = clave;
      setState((s) => ({ ...s, error: null, loading: !sumar, cargandoMas: sumar }));
      try {
        const sep = path.includes("?") ? "&" : "?";
        const { items, total } = await apiPagina<T>(`${path}${sep}limite=${tamano}&desde=${inicio}`);
        if (actual.current !== clave) return;
        setState((s) => {
          const previos = sumar ? (s.data ?? []) : [];
          const vistos = new Set(previos.map((x) => x.id));
          return { data: [...previos, ...items.filter((x) => !vistos.has(x.id))], total, error: null, loading: false, cargandoMas: false };
        });
      } catch (e) {
        if (actual.current === clave) setState((s) => ({ ...s, error: (e as Error).message, loading: false, cargandoMas: false }));
      }
    },
    [clave, path, tamano],
  );

  useEffect(() => {
    cargar(desde, false);
  }, [cargar, desde]);

  const cargados = state.data?.length ?? 0;
  return {
    ...state,
    hayMas: acumular && cargados < state.total,
    reload: () => cargar(desde, false),
    verMas: () => cargar(cargados, true),
  };
}
