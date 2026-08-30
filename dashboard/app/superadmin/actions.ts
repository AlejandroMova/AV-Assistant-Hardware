"use server";

import { revalidatePath } from "next/cache";
import { apiPost, apiPut } from "@/lib/api";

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

export async function createUser(tid: string, formData: FormData) {
  await apiPost("/api/admin/users", {
    email: formData.get("email"),
    role: "admin", // esta pantalla da de alta admins de un tenant; superadmins se siembran en db.migrate()
    tenant_id: tid,
  });
  revalidatePath(`/superadmin/${tid}`);
}

// M6: solo el superadmin cambia el plan de un tenant.
export async function updatePlan(tid: string, formData: FormData) {
  await apiPut(`/api/admin/tenants/${tid}/plan`, { plan: formData.get("plan") });
  revalidatePath(`/superadmin/${tid}`);
  revalidatePath("/superadmin");
}
