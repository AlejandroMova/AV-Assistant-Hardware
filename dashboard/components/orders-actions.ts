"use server";

import { revalidatePath } from "next/cache";
import { cookies } from "next/headers";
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
  // Prototipo Américas: con payment "acordar", pending = sin confirmar, taken = confirmada.
  status: "pending" | "taken" | "completed" | "cancelled";
  // mostrador = se cobra al recoger; link = pagada con NetPay (el tablero solo
  // recibe las de link ya pagadas, ver GET /api/orders).
  // acordar = pedido en línea sin precio: el vendedor acuerda precio y pago por teléfono.
  payment: "mostrador" | "link" | "acordar";
  paid_at: string | null;
  taken_by: string | null;
  // Quién del correo compartido la tomó (selector del sidebar); null = solo el correo.
  taken_by_name: string | null;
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
  // Factura (027_factura.sql): uso de CFDI y los archivos de la constancia (sin contenido;
  // se bajan con descargarConstancia). Vacíos en pedidos de antes de esto.
  cfdi_use: string | null;
  invoice_files: { id: string; name: string; content_type: string }[];
  eta_from: string | null;
  eta_to: string | null;
  followup_at: string | null;
  followup_by: string | null;
  cancelled_at: string | null;
  cancel_reason: string | null;
  // El backend decide cuándo toca avisarle al vendedor (orders_routes._RECORDAR).
  recordar: boolean;
  shipping: {
    recibe: string; calle: string; num_ext: string; num_int: string | null; colonia: string;
    cp: string; municipio: string; estado: string; referencias: string | null;
  } | null;
};

// Pedidos en línea (M14): además lo de envío y la paquetería/guía.
export type OnlineOrder = Order & {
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

// Un archivo de la constancia de situación fiscal de una orden. Base64, igual que el Excel.
export async function descargarConstancia(orderId: string, fileId: string) {
  return apiGetBytes(`/api/orders/${orderId}/invoice-files/${fileId}`);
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

// Quién está usando la cuenta en ESTE dispositivo (schema/026_operadores.sql): cookie y no
// DB, así dos tablets con el mismo correo no chocan. La valida el backend al tomar.
const OPERADOR = "operador";

export async function operadorActual(): Promise<string> {
  return cookies().get(OPERADOR)?.value ?? "";
}

// Si el correo tiene nombres guardados, tomar sin uno elegido (y vigente) no se puede.
export async function faltaOperador(operadores: string[] = []): Promise<boolean> {
  return operadores.length > 0 && !operadores.includes(await operadorActual());
}

export async function elegirOperador(nombre: string) {
  cookies().set(OPERADOR, nombre, { path: "/", maxAge: 60 * 60 * 24 * 365, sameSite: "lax" });
  revalidatePath("/", "layout");
}

export async function agregarOperador(nombre: string): Promise<ActionResult> {
  try {
    await apiPost("/api/me/operadores", { nombre });
  } catch (e) {
    return { ok: false, message: errorMessage(e) };
  }
  await elegirOperador(nombre.trim());
  return { ok: true };
}

export async function takeOrder(id: string): Promise<ActionResult> {
  return act(`/api/orders/${id}/take`, { operador: (await operadorActual()) || null });
}

// Prototipo Américas: seguimiento, cancelación y recordatorios del panel.
export type Reminder = { id: string; number: number; nombre: string | null };

export async function listReminders(): Promise<Reminder[]> {
  return apiGet<Reminder[]>("/api/orders/reminders");
}

export async function followUp(id: string): Promise<ActionResult> {
  return act(`/api/orders/${id}/followup`, { operador: (await operadorActual()) || null });
}

export async function cancelOrder(id: string, motivo: string): Promise<ActionResult> {
  return act(`/api/orders/${id}/cancel`, { motivo, operador: (await operadorActual()) || null });
}

export async function completeOrder(id: string): Promise<ActionResult> {
  return act(`/api/orders/${id}/complete`);
}

// M14: al marcar "Enviado", paquetería y guía opcionales.
export async function shipOrder(id: string, carrier: string, tracking: string): Promise<ActionResult> {
  return act(`/api/orders/${id}/complete`, { carrier: carrier || null, tracking: tracking || null });
}
