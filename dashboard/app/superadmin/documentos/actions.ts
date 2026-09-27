"use server";

import { revalidatePath } from "next/cache";
import { apiDelete, apiGet, apiPost, apiPut, apiUpload } from "@/lib/api";

// M13 — fichas técnicas en PDF. El <input type=file> vive en el client component;
// estas acciones corren en el server (donde está el access token) y hablan con
// documentos_routes.py. Subir es en dos pasos, como el CSV: extraer (no guarda) y
// guardar con el texto ya revisado.

export type Documento = {
  id: string;
  marca: string;
  titulo: string;
  created_at: string;
  paginas: number;
  tiendas: number;
};

export type Extraccion = { paginas?: string[]; warnings?: string[]; error?: string };

function detalle(data: unknown, status: number): string {
  const d = (data as { detail?: unknown })?.detail ?? data;
  return typeof d === "string" ? d : `error ${status}`;
}

export async function extraerPdf(fd: FormData): Promise<Extraccion> {
  const file = fd.get("file");
  if (!(file instanceof File) || file.size === 0) return { error: "selecciona un PDF" };
  const { status, data } = await apiUpload<Extraccion>(
    "/api/admin/documentos/extraer",
    await file.arrayBuffer(),
    "application/pdf",
  );
  return status >= 400 ? { error: detalle(data, status) } : data;
}

export async function guardarDocumento(fd: FormData): Promise<{ error?: string }> {
  const file = fd.get("file");
  if (!(file instanceof File)) return { error: "falta el PDF" };
  try {
    await apiPost("/api/admin/documentos", {
      marca: String(fd.get("marca") ?? ""),
      titulo: String(fd.get("titulo") ?? ""),
      pdf_base64: Buffer.from(await file.arrayBuffer()).toString("base64"),
      paginas: JSON.parse(String(fd.get("paginas") ?? "[]")),
    });
  } catch (e) {
    return { error: String(e) };
  }
  revalidatePath("/superadmin/documentos");
  return {};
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
