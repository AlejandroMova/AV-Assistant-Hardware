"use server";

import { revalidatePath } from "next/cache";
import { apiPut, apiUpload } from "@/lib/api";

// M5 — el <input type=file> y los color pickers viven en un client component;
// estas acciones corren en el server (donde está el access token) y reenvían al
// backend, igual que /admin/catalogo (M3).

export type Branding = {
  brand_logo_url: string | null;
  brand_accent: string;
  brand_navbar_bg: string;
  brand_navbar_text: string;
};

export type ColorFields = Pick<Branding, "brand_accent" | "brand_navbar_bg" | "brand_navbar_text">;

export async function updateBranding(fields: Partial<ColorFields>): Promise<Branding> {
  const r = await apiPut<Branding>("/api/branding", fields);
  revalidatePath("/admin/marca");
  return r;
}

export type LogoResult = { status: number; brand_logo_url?: string; error?: string };

export async function uploadLogo(fd: FormData): Promise<LogoResult> {
  const file = fd.get("file");
  if (!(file instanceof File) || file.size === 0) {
    return { status: 400, error: "selecciona una imagen" };
  }
  const { status, data } = await apiUpload<Record<string, unknown>>(
    "/api/branding/logo",
    await file.arrayBuffer(),
    file.type,
  );
  if (status >= 400) {
    return { status, error: String((data as { detail?: unknown })?.detail ?? status) };
  }
  revalidatePath("/admin/marca");
  return { status, brand_logo_url: (data as Branding).brand_logo_url ?? undefined };
}
