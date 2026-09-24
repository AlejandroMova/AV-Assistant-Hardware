"use server";

import { apiDelete, apiGet } from "@/lib/api";

// Fichas de producto (ver <product_facts> en agent.py): lo que el asistente
// investigó en internet por sku+clave, vía guardar_ficha. Solo lectura y
// borrado de superadmin -- ver CLAUDE.md, sección "Trabajo completo:
// mostrar_pasos + paso" / "Fichas de producto" (decisión: nadie más las ve).
export type Ficha = {
  sku: string;
  nombre: string | null;
  clave: string;
  valor: string;
  fuente: string;
  updated_at: string;
};

export async function listFichas(storeId: string, q: string): Promise<Ficha[]> {
  const qs = q.trim() ? `?q=${encodeURIComponent(q.trim())}` : "";
  return apiGet<Ficha[]>(`/api/admin/stores/${storeId}/fichas${qs}`);
}

export async function deleteFicha(storeId: string, sku: string, clave: string): Promise<void> {
  // El asistente la vuelve a investigar la próxima vez que la necesite (misma
  // búsqueda perezosa) -- borrar aquí no rompe nada, solo reinicia esa ficha.
  await apiDelete(
    `/api/admin/stores/${storeId}/fichas/${encodeURIComponent(sku)}/${encodeURIComponent(clave)}`,
  );
}
