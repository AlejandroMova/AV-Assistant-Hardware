"use server";

import { revalidatePath } from "next/cache";
import { apiDelete, apiPost, apiPut, apiUpload } from "@/lib/api";

// M15 — campañas del asistente en línea (campaigns_routes.py).
export type Campaign = {
  id: string;
  slug: string;
  name: string;
  message: string;
  offer: string;
  title: string | null;
  subtitle: string | null;
  image_url: string | null;
  accent: string | null;
  expires_at: string | null;
  active: boolean;
  created_at: string;
  conversaciones: number;
  pedidos: number;
  ventas: number;
  coupon: {
    id: string;
    code: string;
    kind: "fixed" | "percent" | "per_unit";
    value: number;
    min_total: number | null;
    max_uses: number | null;
    uses: number;
    skus: string[] | null;
  } | null;
};

const LISTA = "/admin/en-linea/campanas";

function num(formData: FormData, key: string): number | null {
  const v = String(formData.get(key) ?? "").trim();
  return v ? Number(v) : null;
}

function texto(formData: FormData, key: string): string | null {
  return String(formData.get(key) ?? "").trim() || null;
}

// apiPost lanza "<path> -> <status> <body>"; se le enseña al admin solo el `detail`
// (un string nuestro, o la lista de errores de validación de FastAPI).
function detail(e: unknown): string {
  const body = String(e instanceof Error ? e.message : e).replace(/^[^>]*-> \d+ /, "");
  try {
    const d = JSON.parse(body).detail;
    if (typeof d === "string") return d;
    if (Array.isArray(d) && d[0]?.msg) return String(d[0].msg).replace(/^Value error, /, "");
  } catch {}
  return "No se pudo guardar la campaña. Revisa los datos.";
}

// Lo que se edita después de crearla (la campaña sin su slug ni su cupón).
function textos(formData: FormData) {
  return {
    name: formData.get("name"),
    message: formData.get("message"),
    offer: formData.get("offer"),
    title: texto(formData, "title"),
    subtitle: texto(formData, "subtitle"),
    // Sin la casilla «Color propio», el de la marca.
    accent: formData.get("use_accent") ? formData.get("accent") : null,
    expires_at: texto(formData, "expires_at"),
    active: formData.get("active") !== null,
  };
}

export async function createCampaign(formData: FormData): Promise<{ error: string; id?: string }> {
  let id = "";
  try {
    const conCupon = formData.get("with_coupon") !== null;
    const r = await apiPost<{ id: string }>("/api/campaigns", {
      ...textos(formData),
      slug: String(formData.get("slug") ?? "").trim().toLowerCase(),
      coupon: conCupon
        ? {
            kind: formData.get("kind"),
            value: num(formData, "value"),
            min_total: num(formData, "min_total"),
            max_uses: num(formData, "max_uses"),
            // "Solo algunos productos": el buscador deja los skus en un hidden, separados por coma.
            skus:
              formData.get("scope") === "some"
                ? String(formData.get("skus") ?? "").split(",").filter(Boolean)
                : null,
          }
        : null,
    });
    id = r.id;
  } catch (e) {
    return { error: detail(e) };
  }
  revalidatePath(LISTA);
  return { error: "", id };
}

export async function updateCampaign(id: string, formData: FormData): Promise<{ error: string }> {
  try {
    await apiPut(`/api/campaigns/${id}`, textos(formData));
  } catch (e) {
    return { error: detail(e) };
  }
  revalidatePath(LISTA);
  return { error: "" };
}

// Activar/desactivar desde la tabla: el PUT lleva la campaña completa.
export async function setCampaignActive(c: Campaign, active: boolean) {
  await apiPut(`/api/campaigns/${c.id}`, {
    name: c.name, message: c.message, offer: c.offer, title: c.title, subtitle: c.subtitle,
    accent: c.accent, expires_at: c.expires_at, active,
  });
  revalidatePath(LISTA);
}

export async function deleteCampaign(id: string) {
  await apiDelete(`/api/campaigns/${id}`);
  revalidatePath(LISTA);
}

export async function uploadCampaignImage(id: string, fd: FormData): Promise<{ error: string; url?: string }> {
  const file = fd.get("file");
  if (!(file instanceof File) || file.size === 0) return { error: "selecciona una imagen" };
  const { status, data } = await apiUpload<{ image_url?: string; detail?: unknown }>(
    `/api/campaigns/${id}/image`,
    await file.arrayBuffer(),
    file.type,
  );
  if (status >= 400) return { error: String(data?.detail ?? status) };
  revalidatePath(LISTA);
  return { error: "", url: data.image_url };
}
