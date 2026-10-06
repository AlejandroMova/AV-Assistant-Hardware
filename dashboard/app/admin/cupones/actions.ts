"use server";

import { revalidatePath } from "next/cache";
import { apiDelete, apiPost, apiPut } from "@/lib/api";

export type Coupon = {
  id: string;
  store_id: string;
  store_name: string;
  code: string;
  description: string;
  kind: "fixed" | "percent" | "per_unit";
  value: number;
  min_total: number | null;
  expires_at: string | null;
  max_uses: number | null;
  uses: number;
  active: boolean;
  skus: string[] | null; // null = todos los productos
  created_at: string;
};

export type CouponProduct = { store_id: string; sku: string; name: string; price: number | null };

// Opcionales vacíos -> null (sin límite).
function num(formData: FormData, key: string): number | null {
  const v = String(formData.get(key) ?? "").trim();
  return v ? Number(v) : null;
}

// apiPost lanza "<path> -> <status> <body>"; se le enseña al admin solo el `detail`.
function detail(e: unknown): string {
  const body = String(e instanceof Error ? e.message : e).replace(/^[^>]*-> \d+ /, "");
  try {
    const d = JSON.parse(body).detail;
    if (typeof d === "string") return d;
    // Error de validación de FastAPI (p. ej. un porcentaje de más de 100).
    if (Array.isArray(d) && d[0]?.msg) return String(d[0].msg).replace(/^Value error, /, "");
  } catch {}
  return "No se pudo crear el cupón. Revisa los datos.";
}

export async function createCoupon(formData: FormData): Promise<{ error: string }> {
  try {
    await apiPost("/api/coupons", {
      store_id: formData.get("store_id"),
      code: formData.get("code"),
      description: formData.get("description") ?? "",
      kind: formData.get("kind"),
      value: num(formData, "value"),
      min_total: num(formData, "min_total"),
      expires_at: String(formData.get("expires_at") ?? "") || null,
      max_uses: num(formData, "max_uses"),
      // "Solo algunos productos": el buscador deja los skus en un hidden, separados por coma.
      skus:
        formData.get("scope") === "some"
          ? String(formData.get("skus") ?? "").split(",").filter(Boolean)
          : null,
    });
  } catch (e) {
    return { error: detail(e) };
  }
  revalidatePath("/admin/cupones");
  return { error: "" };
}

export async function setCouponActive(id: string, active: boolean) {
  await apiPut(`/api/coupons/${id}`, { active });
  revalidatePath("/admin/cupones");
}

export async function deleteCoupon(id: string) {
  await apiDelete(`/api/coupons/${id}`);
  revalidatePath("/admin/cupones");
}
