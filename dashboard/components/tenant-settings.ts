import { apiGet } from "@/lib/api";
import type { StoreProfile } from "@/components/store-profile-actions";
import type { OnlineSettings } from "@/app/admin/en-linea/configuracion/form";
import type { Branding } from "@/app/admin/marca/actions";
import type { PaymentStore } from "@/app/admin/marca/netpay-form";

// Rediseño 2026-10: Marca, Tiendas y en línea, y Pagos y facturas leen lo mismo que antes leía
// solo Marca (+ la configuración del en línea). Mismos endpoints de siempre; `tenantId` = el
// tenant que eligió el superadmin, ausente = el del admin logueado.
export type BrandingResponse = Branding & {
  stores: (PaymentStore & { qr_token: string })[]; // sucursales y el en línea, si está prendido
  netpay_key_hint: string | null;
  payment_providers: { id: string; name: string }[];
  invoice_enabled: boolean;
};

export type OnlineData = OnlineSettings & { id: string; conversaciones: number; conv_limit: number | null };

export type TenantSettings = {
  branding: BrandingResponse;
  // Perfil de cada sucursal (sin el en línea), en el orden de branding.stores.
  sucursales: (StoreProfile & { qr_token: string; orders_enabled: boolean })[];
  // null = el tenant no tiene el en línea prendido.
  online: (OnlineData & { qr_token: string }) | null;
};

// `stores`: el superadmin ya trae las suyas de /api/admin/tenants/{tid}/stores (con special_request).
export async function loadTenantSettings(tenantId?: string, stores?: StoreProfile[]): Promise<TenantSettings> {
  const qs = tenantId ? `?tenant_id=${tenantId}` : "";
  const [branding, profiles] = await Promise.all([
    apiGet<BrandingResponse>(`/api/branding${qs}`),
    stores ? Promise.resolve(stores) : apiGet<StoreProfile[]>("/api/stores"),
  ]);
  const onlineStore = branding.stores.find((s) => s.kind === "online");
  const online = onlineStore ? await apiGet<OnlineData>(`/api/online/settings${qs}`) : null;
  const sucursales = branding.stores
    .filter((s) => s.kind !== "online")
    .flatMap((s) => {
      const p = profiles.find((x) => x.id === s.id);
      return p ? [{ ...p, qr_token: s.qr_token, orders_enabled: s.orders_enabled }] : [];
    });
  return { branding, sucursales, online: online && onlineStore ? { ...online, qr_token: onlineStore.qr_token } : null };
}

// Mensaje del backend en vez del error completo (mismo criterio que las demás pantallas).
export function detalle(e: unknown): string {
  const msg = String(e);
  return /"detail":"([^"]*)"/.exec(msg)?.[1] ?? msg;
}
