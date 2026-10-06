"use server";

import { revalidatePath } from "next/cache";
import { apiGet, apiGetBytes, apiPost } from "@/lib/api";

// Compartido por /ordenes (empleado) y /admin/ordenes (admin) — mismo patrón que
// store-profile-form.tsx + store-profile-actions.ts: componente y acciones a un
// nivel de app/ porque los usa más de una sección.

export type OrderLine = { sku: string; name: string; price: number; qty: number };

export type Order = {
  id: string;
  number: number;
  lines: OrderLine[];
  total: number;
  coupon_code: string | null;
  discount: number;
  status: "pending" | "taken" | "completed";
  // mostrador = se cobra al recoger; link = pagada con NetPay (el tablero solo
  // recibe las de link ya pagadas, ver GET /api/orders).
  payment: "mostrador" | "link";
  paid_at: string | null;
  taken_by: string | null;
  taken_at: string | null;
  completed_at: string | null;
  created_at: string;
  // Dónde se entrega: la sucursal de recogida si viene del asistente en línea (M14).
  store_name: string;
  // M14 — asistente en línea. El tablero de mostrador solo recibe los de recoger.
  en_linea: boolean;
  fulfillment: "recoger" | "envio";
  customer: { nombre: string; telefono: string; correo: string } | null;
  needs_invoice: boolean;
  eta_from: string | null;
  eta_to: string | null;
};

// Pedidos en línea (M14): además lo de envío y la paquetería/guía.
export type OnlineOrder = Order & {
  shipping: {
    recibe: string; calle: string; num_ext: string; num_int: string | null; colonia: string;
    cp: string; municipio: string; estado: string; referencias: string | null;
  } | null;
  shipping_cost: number;
  carrier: string | null;
  tracking: string | null;
};

export type OrderStat = { taken_by: string; taken: number; completed: number };

export async function listOrders(): Promise<Order[]> {
  return apiGet<Order[]>("/api/orders");
}

export async function listOnlineOrders(from: string, to: string): Promise<{ timezone: string; orders: OnlineOrder[] }> {
  return apiGet(`/api/orders/online?from=${from}&to=${to}`);
}

// Excel de los pedidos en línea: base64 porque un Server Action solo regresa datos
// serializables (mismo patrón que la descarga de cotizaciones).
export async function exportOnlineOrders(from: string, to: string) {
  return apiGetBytes(`/api/orders/online.xlsx?from=${from}&to=${to}`);
}

export async function orderStats(): Promise<OrderStat[]> {
  return apiGet<OrderStat[]>("/api/orders/stats");
}

export type ActionResult = { ok: true } | { ok: false; message: string };

// Los 409 del backend (tomada / no lista para completar) son el caso esperado
// de dos empleados a la vez, no un error de verdad — por eso este helper
// devuelve un resultado en vez de lanzar (mismo criterio que createQuote en
// app/quotes/actions.ts con el 402).
function errorMessage(e: unknown): string {
  const msg = String(e);
  return /"detail":"([^"]*)"/.exec(msg)?.[1] ?? msg;
}

async function act(path: string, body: object = {}): Promise<ActionResult> {
  try {
    await apiPost(path, body);
    revalidatePath("/ordenes");
    revalidatePath("/admin/ordenes");
    return { ok: true };
  } catch (e) {
    return { ok: false, message: errorMessage(e) };
  }
}

export async function takeOrder(id: string): Promise<ActionResult> {
  return act(`/api/orders/${id}/take`);
}

export async function completeOrder(id: string): Promise<ActionResult> {
  return act(`/api/orders/${id}/complete`);
}

// M14: al marcar "Enviado", paquetería y guía opcionales.
export async function shipOrder(id: string, carrier: string, tracking: string): Promise<ActionResult> {
  return act(`/api/orders/${id}/complete`, { carrier: carrier || null, tracking: tracking || null });
}
