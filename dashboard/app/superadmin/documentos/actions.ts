"use server";

import { revalidatePath } from "next/cache";
import { apiDelete, apiGet, apiPost, apiPut, urlDelBackend } from "@/lib/api";

// M13 — fichas técnicas en PDF. Estas acciones corren en el server (donde está el
// access token) y hablan con documentos_routes.py. El PDF NO pasa por aquí: una
// Server Action en Vercel acepta ~4.5 MB y los catálogos pesan hasta 24 MB. El
// navegador pide un ticket (ticketDeSubida) y sube directo al backend (view.tsx).

export type Documento = {
  id: string;
  marca: string;
  titulo: string;
  created_at: string;
  paginas: number;
  tiendas: number;
};

export type Extraccion = { paginas?: string[]; warnings?: string[]; error?: string };

// Vence en 15 minutos; se pide uno nuevo en cada subida.
export async function ticketDeSubida(): Promise<{ url: string; ticket: string }> {
  const { ticket } = await apiPost<{ ticket: string }>("/api/admin/documentos/ticket", {});
  return { url: urlDelBackend(), ticket };
}

export async function borrarDocumento(id: string): Promise<void> {
  await apiDelete(`/api/admin/documentos/${id}`);
  revalidatePath("/superadmin/documentos");
}

export async function listarDocumentos(): Promise<Documento[]> {
  return apiGet<Documento[]>("/api/admin/documentos");
}

export async function documentosDeTienda(storeId: string): Promise<string[]> {
  const r = await apiGet<{ documento_ids: string[] }>(`/api/admin/stores/${storeId}/documentos`);
  return r.documento_ids;
}

export async function asignarDocumentos(storeId: string, ids: string[]): Promise<string[]> {
  const r = await apiPut<{ documento_ids: string[] }>(`/api/admin/stores/${storeId}/documentos`, {
    documento_ids: ids,
  });
  return r.documento_ids;
}
