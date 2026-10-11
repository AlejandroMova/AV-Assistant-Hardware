"use server";

import { revalidatePath } from "next/cache";
import { apiPut } from "@/lib/api";

// Q0b — description + store_map. Comparte ruta con catalog_routes.py
// (PUT /api/stores/{id}/profile), que ya resuelve "admin dueño o superadmin"
// con el mismo _owned_store que usa la subida de CSV.

export type StoreProfile = {
  id: string;
  name: string;
  description: string | null;
  store_map: string | null;
  timezone: string;
  kind?: "tienda" | "online"; // M14
  welcome_subtitle?: string | null; // texto junto a Polito en la bienvenida del chat
  // Solo viene de GET /api/admin/tenants/{tid}/stores (superadmin).
  special_request?: string | null;
};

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
    timezone: formData.get("timezone") || null,
    // Sin el campo en el formulario (Cotizaciones) no se manda y el backend no lo toca.
    welcome_subtitle: formData.has("welcome_subtitle") ? formData.get("welcome_subtitle") : undefined,
  });
  for (const p of paths) revalidatePath(p);
  return r;
}

// Solo superadmin: PUT /api/admin/stores/{id}/assistant (admin_routes.py).
export async function updateAssistantSettings(
  storeId: string,
  paths: string[],
  formData: FormData,
): Promise<void> {
  await apiPut(`/api/admin/stores/${storeId}/assistant`, {
    special_request: formData.get("special_request") || null,
  });
  for (const p of paths) revalidatePath(p);
}
