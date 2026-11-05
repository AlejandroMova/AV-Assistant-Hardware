"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { apiDelete, apiPost, apiPut, apiUpload } from "@/lib/api";

// ponytail: si el POST falla (slug duplicado, etc.) la acción lanza y Next pinta
// su error boundary. Para una herramienta interna de un solo operador alcanza;
// subir a useActionState con error inline si molesta.

export async function createTenant(formData: FormData) {
  await apiPost("/api/admin/tenants", {
    name: formData.get("name"),
    slug: formData.get("slug"),
    plan: formData.get("plan") || "esencial",
  });
  revalidatePath("/superadmin");
}

export async function createStore(tid: string, formData: FormData) {
  await apiPost(`/api/admin/tenants/${tid}/stores`, {
    name: formData.get("name"),
    location: formData.get("location") || null,
    language: formData.get("language") || "Spanish (México)",
    store_map: formData.get("store_map") || null,
  });
  revalidatePath(`/superadmin/${tid}`);
}

export async function rotateToken(sid: string) {
  await apiPost(`/api/admin/stores/${sid}/rotate-token`, {});
  revalidatePath("/superadmin/qr");
}

// Cartel(es)/QR final por tienda: los compone Claude Design a partir de lo que
// baja /superadmin/qr, y el superadmin los sube aquí, uno o varios (tamaños,
// idiomas, entrada/pasillo). El admin de esa tienda solo los ve y descarga
// (/admin/impresos) — nunca sube, por eso no hay acción gemela ahí.
export type StoreAsset = { id: string; kind: "qr" | "poster"; label: string | null; url: string; created_at: string };
export type AssetResult = { status: number; asset?: StoreAsset; error?: string };

export async function uploadAsset(
  storeId: string,
  kind: "qr" | "poster",
  fd: FormData,
): Promise<AssetResult> {
  const file = fd.get("file");
  if (!(file instanceof File) || file.size === 0) {
    return { status: 400, error: "selecciona un archivo" };
  }
  const label = String(fd.get("label") ?? "").trim();
  const qs = label ? `?label=${encodeURIComponent(label)}` : "";
  const { status, data } = await apiUpload<Record<string, unknown>>(
    `/api/stores/${storeId}/assets/${kind}${qs}`,
    await file.arrayBuffer(),
    file.type,
  );
  if (status >= 400) {
    return { status, error: String((data as { detail?: unknown })?.detail ?? status) };
  }
  revalidatePath("/superadmin/qr");
  revalidatePath("/admin/impresos");
  return { status, asset: data as StoreAsset };
}

export async function deleteAsset(storeId: string, assetId: string) {
  await apiDelete(`/api/stores/${storeId}/assets/${assetId}`);
  revalidatePath("/superadmin/qr");
  revalidatePath("/admin/impresos");
}

export async function createUser(tid: string, formData: FormData) {
  let error = "";
  try {
    const { auth0_invite } = await apiPost<{ auth0_invite: string }>("/api/admin/users", {
      email: formData.get("email"),
      // admin o user (empleado, solo tablero de órdenes) — superadmins se siembran
      // en db.migrate(), no desde esta pantalla.
      role: formData.get("role") || "admin",
      tenant_id: tid,
      store_ids: formData.getAll("store_ids"),
      all_stores: formData.get("all_stores") === "on",
    });
    // El usuario ya quedó pre-autorizado — esto solo avisa si el correo de
    // invitación de Auth0 no salió.
    if (auth0_invite.startsWith("error:")) error = "El usuario quedó autorizado, pero no se pudo enviar el correo de invitación.";
  } catch (e) {
    // apiPost lanza "<path> -> <status> <body>"; al usuario solo le enseñamos el
    // `detail` del backend. 409 = el email ya existe en `users`.
    const [, status, body] = (e instanceof Error ? e.message : "").match(/-> (\d+) ([\s\S]*)$/) ?? [];
    let detail: unknown;
    try {
      detail = JSON.parse(body).detail;
    } catch {}
    error =
      status === "409" ? "Ese usuario ya fue creado."
      : typeof detail === "string" ? detail.charAt(0).toUpperCase() + detail.slice(1) + "."
      : "No se pudo crear el usuario.";
  }
  revalidatePath(`/superadmin/${tid}`);
  // redirect lanza, por eso va fuera del try. Sin ?error= limpia el aviso anterior.
  redirect(`/superadmin/${tid}${error ? `?error=${encodeURIComponent(error)}` : ""}`);
}

export async function updateUserStores(tid: string, email: string, formData: FormData) {
  let error = "";
  try {
    await apiPut(`/api/admin/tenants/${tid}/users/${encodeURIComponent(email)}/stores`, {
      store_ids: formData.getAll("store_ids"),
      all_stores: formData.get("all_stores") === "on",
    });
  } catch {
    error = "Elige al menos una tienda.";
  }
  revalidatePath(`/superadmin/${tid}`);
  // Con error se queda abierta la fila de edición; sin error se cierra.
  redirect(
    error
      ? `/superadmin/${tid}?edit=${encodeURIComponent(email)}&edit_error=${encodeURIComponent(error)}`
      : `/superadmin/${tid}`,
  );
}

export async function deleteUser(tid: string, email: string) {
  await apiDelete(`/api/admin/tenants/${tid}/users/${encodeURIComponent(email)}`);
  revalidatePath(`/superadmin/${tid}`);
}

// M6: solo el superadmin cambia el plan de un tenant.
export async function updatePlan(tid: string, formData: FormData) {
  await apiPut(`/api/admin/tenants/${tid}/plan`, { plan: formData.get("plan") });
  revalidatePath(`/superadmin/${tid}`);
  revalidatePath("/superadmin");
}

// M9: fechas de pago, registro manual (sin Stripe). Un input date vacío llega
// como "" en el FormData — se manda como null para limpiar el campo en vez de
// que pydantic truene intentando parsear una fecha vacía.
export async function updatePayment(tid: string, formData: FormData) {
  await apiPut(`/api/admin/tenants/${tid}/payment`, {
    last_payment_at: formData.get("last_payment_at") || null,
    next_due_at: formData.get("next_due_at") || null,
  });
  revalidatePath(`/superadmin/${tid}`);
  revalidatePath("/superadmin");
}

// M9: suspender/reactivar — el status que cambia lo lleva un <input hidden> en
// el propio <form>, mismo patrón que el resto de las acciones de esta pantalla.
export async function updateStatus(tid: string, formData: FormData) {
  await apiPut(`/api/admin/tenants/${tid}/status`, { status: formData.get("status") });
  revalidatePath(`/superadmin/${tid}`);
  revalidatePath("/superadmin");
}

// Q2 — créditos de cotización. Semántica de SET, no de delta: el formulario
// manda el saldo completo. monthly_credits llega vacío -> null -> apaga la
// mesada (cuenta demo con X créditos fijos que nunca se recargan).
export async function updateCredits(tid: string, formData: FormData) {
  await apiPut(`/api/admin/tenants/${tid}/credits`, {
    credits: Number(formData.get("credits") || 0),
    monthly_credits: formData.get("monthly_credits") ? Number(formData.get("monthly_credits")) : null,
  });
  revalidatePath(`/superadmin/${tid}`);
}

// M14: prender/apagar el asistente en línea y su límite de conversaciones al mes
// (vacío = sin límite). "enabled" lo lleva un <input hidden>, como updateStatus.
export async function updateOnline(tid: string, formData: FormData) {
  const limite = formData.get("conv_limit");
  await apiPut(`/api/admin/tenants/${tid}/online`, {
    enabled: formData.get("enabled") === "true",
    conv_limit: limite ? Number(limite) : null,
  });
  revalidatePath(`/superadmin/${tid}`);
  revalidatePath(`/superadmin/${tid}/en-linea`);
  revalidatePath("/superadmin");
}

// Prototipo Américas: pedidos sin precio que confirma un vendedor por teléfono.
export async function updateSinPrecios(tid: string, formData: FormData) {
  await apiPut(`/api/admin/tenants/${tid}/sin-precios`, { enabled: formData.get("enabled") === "true" });
  revalidatePath(`/superadmin/${tid}/en-linea`);
}

// M9: alta de un usuario superadmin — sin tenant, a diferencia de createUser (que
// siempre ata el nuevo usuario al tenant de la pantalla en la que vive).
export async function createSuperadmin(formData: FormData) {
  await apiPost("/api/admin/users", {
    email: formData.get("email"),
    role: "superadmin",
    tenant_id: null,
  });
  revalidatePath("/superadmin");
}
