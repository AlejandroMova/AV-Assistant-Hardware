"use server";

import { revalidatePath } from "next/cache";
import { apiUpload } from "@/lib/api";

// M3 — el <input type=file> vive en un client component; estas acciones corren en
// el server (donde está el access token) y reenvían el CSV crudo al backend.

export type UploadResult = {
  status: number;
  item_count?: number;
  warnings?: string[];
  errors?: string[];
  sample?: Record<string, unknown>[];
  dry_run?: boolean;
};

async function send(storeId: string, fd: FormData, dryRun: boolean): Promise<UploadResult> {
  const file = fd.get("file");
  if (!(file instanceof File) || file.size === 0) {
    return { status: 400, errors: ["selecciona un archivo CSV"] };
  }
  const { status, data } = await apiUpload<Record<string, unknown>>(
    `/api/stores/${storeId}/catalog?dry_run=${dryRun}`,
    await file.arrayBuffer(),
  );
  if (status >= 400) {
    // FastAPI envuelve el dict de detail bajo `detail`.
    const d = (data?.detail ?? data) as Record<string, unknown>;
    return {
      status,
      errors: (d?.errors as string[]) ?? [String(d?.detail ?? d ?? status)],
      warnings: (d?.warnings as string[]) ?? [],
    };
  }
  return { ...(data as UploadResult), status };
}

export async function previewCatalog(storeId: string, fd: FormData): Promise<UploadResult> {
  return send(storeId, fd, true);
}

export async function commitCatalog(storeId: string, fd: FormData): Promise<UploadResult> {
  const r = await send(storeId, fd, false);
  if (r.status < 400) revalidatePath("/admin/catalogo");
  return r;
}
