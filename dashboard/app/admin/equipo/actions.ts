"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { apiDelete, apiPost, apiPut } from "@/lib/api";

// operadores: las personas que usan ese correo (las agregan desde el sidebar).
export type Employee = { email: string; role: string; created_at: string; operadores: string[] };

// Mismo manejo de errores que createUser de superadmin: el aviso va en ?error=.
export async function addEmployee(formData: FormData) {
  let error = "";
  try {
    const { auth0_invite } = await apiPost<{ auth0_invite: string }>("/api/team", {
      email: formData.get("email"),
      role: formData.get("role") || "user",
      store_ids: formData.getAll("store_ids"),
      all_stores: formData.get("all_stores") === "on",
    });
    if (auth0_invite.startsWith("error:")) error = "El usuario quedó autorizado, pero no se pudo enviar el correo de invitación.";
  } catch (e) {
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
  revalidatePath("/admin/equipo");
  redirect(`/admin/equipo${error ? `?error=${encodeURIComponent(error)}` : ""}`);
}

export async function removeEmployee(email: string) {
  await apiDelete(`/api/team/${encodeURIComponent(email)}`);
  revalidatePath("/admin/equipo");
}

// Renombrar también corrige el nombre en las órdenes que ya tomó; borrar no las toca.
export async function renombrarOperador(email: string, nombre: string, formData: FormData) {
  await apiPut(`/api/team/${encodeURIComponent(email)}/operadores`, { nombre, nuevo: formData.get("nuevo") });
  revalidatePath("/admin", "layout");
}

export async function borrarOperador(email: string, nombre: string) {
  await apiDelete(`/api/team/${encodeURIComponent(email)}/operadores?nombre=${encodeURIComponent(nombre)}`);
  revalidatePath("/admin", "layout");
}
