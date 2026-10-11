"use server";

import { revalidatePath } from "next/cache";
import { apiDelete, apiPut, apiUpload } from "@/lib/api";

// M5 — el <input type=file> y los color pickers viven en un client component;
// estas acciones corren en el server (donde está el access token) y reenvían al
// backend, igual que /admin/catalogo (M3).

export type Branding = {
  brand_logo_url: string | null;
  brand_accent: string;
  brand_navbar_bg: string;
  brand_navbar_text: string;
  brand_slogan: string | null; // tarjeta de bienvenida del chat; null = sin línea
};

export type ColorFields = Pick<Branding, "brand_accent" | "brand_navbar_bg" | "brand_navbar_text">;

// tenantId: ausente = el tenant del usuario logueado (admin); presente = el
// tenant que el superadmin está editando desde /superadmin/[tid]/marca. El
// backend (branding_routes._resolve_tenant) valida los dos casos.
export async function updateBranding(fields: Partial<ColorFields & { brand_slogan: string }>, tenantId?: string): Promise<Branding> {
  const qs = tenantId ? `?tenant_id=${tenantId}` : "";
  const r = await apiPut<Branding>(`/api/branding${qs}`, fields);
  revalidatePath(tenantId ? `/superadmin/${tenantId}/marca` : "/admin/marca");
  return r;
}

export type LogoResult = { status: number; brand_logo_url?: string; error?: string };

export async function uploadLogo(fd: FormData, tenantId?: string): Promise<LogoResult> {
  const file = fd.get("file");
  if (!(file instanceof File) || file.size === 0) {
    return { status: 400, error: "selecciona una imagen" };
  }
  const qs = tenantId ? `?tenant_id=${tenantId}` : "";
  const { status, data } = await apiUpload<Record<string, unknown>>(
    `/api/branding/logo${qs}`,
    await file.arrayBuffer(),
    file.type,
  );
  if (status >= 400) {
    return { status, error: String((data as { detail?: unknown })?.detail ?? status) };
  }
  revalidatePath(tenantId ? `/superadmin/${tenantId}/marca` : "/admin/marca");
  return { status, brand_logo_url: (data as Branding).brand_logo_url ?? undefined };
}

// Llave de NetPay del tenant (pagar con link en el chat de todas sus sucursales):
// PUT/DELETE /api/branding/netpay. Regresa un resultado en vez de lanzar: en producción
// Next esconde el mensaje de un error lanzado en una Server Action, y «NetPay rechazó la
// llave» es justo lo que el admin tiene que leer.
export type NetPayResult = { ok: true; hint: string | null } | { ok: false; message: string };

function detail(e: unknown): string {
  const msg = String(e);
  return /"detail":"([^"]*)"/.exec(msg)?.[1] ?? msg;
}

export async function saveNetPayKey(secretKey: string, tenantId?: string): Promise<NetPayResult> {
  const qs = tenantId ? `?tenant_id=${tenantId}` : "";
  try {
    const r = await apiPut<{ netpay_key_hint: string }>(`/api/branding/netpay${qs}`, { secret_key: secretKey });
    revalidatePath(tenantId ? `/superadmin/${tenantId}/marca` : "/admin/marca");
    return { ok: true, hint: r.netpay_key_hint };
  } catch (e) {
    return { ok: false, message: detail(e) };
  }
}

// Pago con tarjeta de una sucursal o del en línea: prendido/apagado y proveedor (pagos.py).
// Factura en el carrito del chat, prendida o apagada para todas las sucursales y el en línea.
export async function saveInvoice(enabled: boolean, tenantId?: string): Promise<NetPayResult> {
  const qs = tenantId ? `?tenant_id=${tenantId}` : "";
  try {
    await apiPut(`/api/branding/invoice${qs}`, { enabled });
    revalidatePath(tenantId ? `/superadmin/${tenantId}/marca` : "/admin/marca");
    return { ok: true, hint: null };
  } catch (e) {
    return { ok: false, message: detail(e) };
  }
}

export async function saveStorePayment(
  storeId: string,
  enabled: boolean,
  provider: string,
  tenantId?: string,
): Promise<NetPayResult> {
  const qs = tenantId ? `?tenant_id=${tenantId}` : "";
  try {
    await apiPut(`/api/branding/stores/${storeId}/payment${qs}`, { enabled, provider });
    revalidatePath(tenantId ? `/superadmin/${tenantId}/marca` : "/admin/marca");
    return { ok: true, hint: null };
  } catch (e) {
    return { ok: false, message: detail(e) };
  }
}

export async function saveStoreOrders(storeId: string, enabled: boolean, tenantId?: string): Promise<NetPayResult> {
  const qs = tenantId ? `?tenant_id=${tenantId}` : "";
  try {
    await apiPut(`/api/branding/stores/${storeId}/orders${qs}`, { enabled });
    revalidatePath(tenantId ? `/superadmin/${tenantId}/marca` : "/admin/marca");
    return { ok: true, hint: null };
  } catch (e) {
    return { ok: false, message: detail(e) };
  }
}

export async function removeNetPayKey(tenantId?: string): Promise<NetPayResult> {
  const qs = tenantId ? `?tenant_id=${tenantId}` : "";
  try {
    await apiDelete(`/api/branding/netpay${qs}`);
    revalidatePath(tenantId ? `/superadmin/${tenantId}/marca` : "/admin/marca");
    return { ok: true, hint: null };
  } catch (e) {
    return { ok: false, message: detail(e) };
  }
}
