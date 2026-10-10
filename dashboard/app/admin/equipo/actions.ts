"use server";

import { revalidatePath } from "next/cache";
import { apiDelete, apiPost, apiPut } from "@/lib/api";

// operadores: las personas que usan ese correo (las agregan desde el sidebar).
export type Employee = { email: string; role: string; created_at: string; operadores: string[] };

export async function addEmployee(formData: FormData) {
  await apiPost("/api/team", { email: formData.get("email") });
  revalidatePath("/admin/equipo");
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
