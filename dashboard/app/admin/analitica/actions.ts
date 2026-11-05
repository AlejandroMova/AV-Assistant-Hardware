"use server";

import { apiGet, apiGetText } from "@/lib/api";

// M7 — igual que catalogo/marca: el fetch con el access token corre en el server,
// la pantalla (client component) solo llama estas acciones.

export type Bucket = { query: string; count: number };
export type CategoryBucket = { category: string; count: number };
export type HourBucket = { dow: number; hour: number; count: number };
export type DayBucket = { day: string; conversations: number; messages: number };
// M11 — carrito y ventas.
export type ProductBucket = { sku: string; name: string; count: number };
export type OrdersSummary = {
  orders_created: number;
  orders_completed: number;
  sales_created: number;
  sales_completed: number;
  ticket_created: number;
  ticket_completed: number;
};
export type AttentionTime = { sessions: number; avg_seconds: number; median_seconds: number };
// Resueltas vs. al vendedor — todos los planes.
export type Handoffs = { conversations: number; handed_off: number };

export type AnalyticsData = {
  store_id: string;
  store_name: string;
  from: string;
  to: string;
  analytics_advanced: boolean;
  top_searches: Bucket[];
  zero_results: Bucket[] | null;
  peak_hours: HourBucket[];
  categories: CategoryBucket[];
  volume: DayBucket[];
  top_cart_adds: ProductBucket[] | null;
  shown_not_added: ProductBucket[] | null;
  orders_summary: OrdersSummary | null;
  // Prototipo Américas: null si no hay pedidos que confirme un vendedor en el rango.
  confirmacion: {
    recibidos: number;
    confirmados: number;
    cancelados: number;
    sin_confirmar: number;
    productos: { sku: string; name: string; veces: number; piezas: number }[];
    motivos: { motivo: string; veces: number }[];
  } | null;
  attention_time: AttentionTime | null;
  handoffs: Handoffs;
  handoff_topics: Bucket[];
};

// storeId: uuid de una sucursal, "online" o "todo" (M14). tenantId solo lo manda el
// superadmin (no tiene tenant propio para "todo"/"online").
function qs(storeId: string, from: string, to: string, tenantId?: string, extra?: Record<string, string>) {
  return new URLSearchParams({ store_id: storeId, from, to, ...(tenantId ? { tenant_id: tenantId } : {}), ...extra }).toString();
}

export async function fetchAnalytics(
  storeId: string,
  from: string,
  to: string,
  tenantId?: string,
): Promise<{ data?: AnalyticsData; error?: string }> {
  try {
    return { data: await apiGet<AnalyticsData>(`/api/analytics?${qs(storeId, from, to, tenantId)}`) };
  } catch (e) {
    return { error: String(e) };
  }
}

export async function exportCsv(
  storeId: string,
  from: string,
  to: string,
  tenantId?: string,
): Promise<{ csv?: string; filename?: string; error?: string }> {
  try {
    const { text, filename } = await apiGetText(
      `/api/analytics?${qs(storeId, from, to, tenantId, { format: "csv" })}`,
    );
    return { csv: text, filename: filename ?? "analitica.csv" };
  } catch (e) {
    return { error: String(e) };
  }
}
