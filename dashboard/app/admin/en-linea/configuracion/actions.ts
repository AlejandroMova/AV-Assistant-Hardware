"use server";

import { revalidatePath } from "next/cache";
import { apiPut } from "@/lib/api";

// M14 — PUT /api/online/settings (online_routes.py). Los números vacíos van como null
// (envío gratis desde) o 0; el backend valida rangos y que las sucursales sean del tenant.
// tenantId: solo el superadmin (/superadmin/[tid]/en-linea), que no tiene tenant propio.
export async function saveOnlineSettings(
  tenantId: string | undefined,
  formData: FormData,
): Promise<{ ok: boolean; message: string }> {
  const txt = (k: string) => String(formData.get(k) ?? "").trim();
  const num = (k: string) => Number(txt(k) || 0);
  try {
    await apiPut(`/api/online/settings${tenantId ? `?tenant_id=${tenantId}` : ""}`, {
      name: txt("name"),
      description: txt("description") || null,
      timezone: txt("timezone"),
      catalog_mode: txt("catalog_mode"),
      catalog_store_id: txt("catalog_store_id") || null,
      pickup_mode: txt("pickup_mode"),
      pickup_store_id: txt("pickup_store_id") || null,
      pickup_days_min: num("pickup_days_min"),
      pickup_days_max: num("pickup_days_max"),
      shipping_enabled: formData.get("shipping_enabled") === "on",
      shipping_cost: num("shipping_cost"),
      free_shipping_from: txt("free_shipping_from") ? num("free_shipping_from") : null,
      shipping_days_min: num("shipping_days_min"),
      shipping_days_max: num("shipping_days_max"),
      shipping_coverage: txt("shipping_coverage") || null,
      contact_phone: txt("contact_phone") || null,
      hours: txt("hours") || null,
      privacy_url: txt("privacy_url") || null,
      welcome_subtitle: txt("welcome_subtitle") || null,
      language: txt("language") || null,
    });
    // Marca (nombre y bienvenida) y Tiendas y en línea guardan con este mismo PUT.
    revalidatePath(tenantId ? `/superadmin/${tenantId}` : "/admin", "layout");
    return { ok: true, message: "Guardado. Los cambios llegan al asistente en aproximadamente un minuto." };
  } catch (e) {
    const msg = String(e);
    const detail = /"msg":"(?:Value error, )?([^"]*)"/.exec(msg)?.[1] ?? /"detail":"([^"]*)"/.exec(msg)?.[1];
    return { ok: false, message: detail ?? msg };
  }
}
