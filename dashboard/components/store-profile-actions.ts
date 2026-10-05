"use server";

import { revalidatePath } from "next/cache";
import { apiDelete, apiPut } from "@/lib/api";

// Q0b — description + store_map. Comparte ruta con catalog_routes.py
// (PUT /api/stores/{id}/profile), que ya resuelve "admin dueño o superadmin"
// con el mismo _owned_store que usa la subida de CSV.

export type StoreProfile = {
  id: string;
  name: string;
  description: string | null;
  store_map: string | null;
  // Solo vienen de GET /api/admin/tenants/{tid}/stores (superadmin).
  special_request?: string | null;
  welcome_subtitle?: string | null;
  // Últimos 4 de la llave de NetPay; null = sin pago con tarjeta. La llave nunca llega aquí.
  netpay_key_hint?: string | null;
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
    welcome_subtitle: formData.get("welcome_subtitle") || null,
  });
  for (const p of paths) revalidatePath(p);
}

// Llave de NetPay de la tienda (pagar con link): PUT/DELETE /api/stores/{id}/netpay
// (catalog_routes.py) — admin dueño o superadmin. Regresa un resultado en vez de
// lanzar: en producción Next esconde el mensaje de un error lanzado en una Server
// Action, y «NetPay rechazó la llave» es justo lo que el admin tiene que leer.
export type NetPayResult = { ok: true; hint: string | null } | { ok: false; message: string };

function detail(e: unknown): string {
  const msg = String(e);
  return /"detail":"([^"]*)"/.exec(msg)?.[1] ?? msg;
}

export async function saveNetPayKey(storeId: string, paths: string[], secretKey: string): Promise<NetPayResult> {
  try {
    const r = await apiPut<{ netpay_key_hint: string }>(`/api/stores/${storeId}/netpay`, { secret_key: secretKey });
    for (const p of paths) revalidatePath(p);
    return { ok: true, hint: r.netpay_key_hint };
  } catch (e) {
    return { ok: false, message: detail(e) };
  }
}

export async function removeNetPayKey(storeId: string, paths: string[]): Promise<NetPayResult> {
  try {
    await apiDelete(`/api/stores/${storeId}/netpay`);
    for (const p of paths) revalidatePath(p);
    return { ok: true, hint: null };
  } catch (e) {
    return { ok: false, message: detail(e) };
  }
}
