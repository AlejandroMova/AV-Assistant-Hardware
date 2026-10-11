"use server";

import { apiGet, apiPut, apiUpload } from "@/lib/api";

// «Fotos» del catálogo (catalog_routes.photos_router). Por tenant + sku: quitar o subir una
// foto vale para todas las sucursales y el en línea. tenantId solo lo manda el superadmin.
export type Foto = { sku: string; name: string; brand: string | null; image: string | null; corregida: boolean };
export type Fotos = { items: Foto[]; more: boolean };

function qs(params: Record<string, string | undefined>) {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v) p.set(k, v);
  const s = p.toString();
  return s ? `?${s}` : "";
}

export async function listFotos(q: string, todos: boolean, offset: number, tenantId?: string): Promise<Fotos> {
  return apiGet<Fotos>(
    `/api/catalog/photos${qs({ q: q.trim(), todos: todos ? "true" : undefined, offset: offset ? String(offset) : undefined, tenant_id: tenantId })}`,
  );
}

export async function quitarFoto(sku: string, tenantId?: string): Promise<void> {
  await apiPut(`/api/catalog/photos/remove${qs({ tenant_id: tenantId })}`, { sku });
}

export async function subirFoto(sku: string, fd: FormData, tenantId?: string): Promise<{ error: string; url?: string }> {
  const file = fd.get("file");
  if (!(file instanceof File) || file.size === 0) return { error: "selecciona una imagen" };
  const { status, data } = await apiUpload<{ image?: string; detail?: unknown }>(
    `/api/catalog/photos/image${qs({ sku, tenant_id: tenantId })}`,
    await file.arrayBuffer(),
    file.type,
  );
  if (status >= 400) return { error: String(data?.detail ?? status) };
  return { error: "", url: data.image };
}
