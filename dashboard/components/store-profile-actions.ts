"use server";

import { revalidatePath } from "next/cache";
import { apiPut } from "@/lib/api";

// Q0b — description + store_map. Comparte ruta con catalog_routes.py
// (PUT /api/stores/{id}/profile), que ya resuelve "admin dueño o superadmin"
// con el mismo _owned_store que usa la subida de CSV.

export type StoreProfile = { id: string; name: string; description: string | null; store_map: string | null };

// paths: qué pantallas revalidar tras guardar — distinto según quién llama
// (/admin/marca, /quotes/settings, /superadmin/[tid]/marca).
export async function updateStoreProfile(
  storeId: string,
  paths: string[],
  formData: FormData,
): Promise<StoreProfile> {
  const r = await apiPut<StoreProfile>(`/api/stores/${storeId}/profile`, {
    name: formData.get("name") || null,
    description: formData.get("description") || null,
    store_map: formData.get("store_map") || null,
  });
  for (const p of paths) revalidatePath(p);
  return r;
}
