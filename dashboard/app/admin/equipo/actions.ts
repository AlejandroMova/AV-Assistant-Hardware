"use server";

import { revalidatePath } from "next/cache";
import { apiDelete, apiPost } from "@/lib/api";

export type Employee = { email: string; role: string; created_at: string };

export async function addEmployee(formData: FormData) {
  await apiPost("/api/team", { email: formData.get("email") });
  revalidatePath("/admin/equipo");
}

export async function removeEmployee(email: string) {
  await apiDelete(`/api/team/${encodeURIComponent(email)}`);
  revalidatePath("/admin/equipo");
}
