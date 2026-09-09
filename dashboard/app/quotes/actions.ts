"use server";

import { revalidatePath } from "next/cache";
import { apiGetBytes, apiPost, apiPut } from "@/lib/api";

// Server actions del producto de cotizaciones. Mismo patrón que
// app/admin/{catalogo,marca}/actions.ts: el token vive en el server, estas
// funciones son el único lugar donde se llama al backend.

export type QuoteLine = {
  kind: "catalog" | "manual";
  sku: string | null;
  description: string;
  qty: number;
  unit_price: number;
  list_price: number | null;
  image: string | null;
  discount_pct: number;
  note: string | null;
};

export type Quote = {
  id: string;
  number: string;
  status: string;
  client_name: string | null;
  client_company: string | null;
  client_email: string | null;
  client_phone: string | null;
  summary: string | null;
  lines: QuoteLine[];
  discount_pct: number;
  tax_rate: number;
  valid_until: string | null;
  terms: string | null;
  total: number;
  credit_charged_at: string | null;
  has_documents: boolean;
  created_at: string;
};

export type QuoteListItem = Pick<Quote, "id" | "number" | "total" | "status" | "created_at"> & {
  client_name: string | null;
  client_company: string | null;
  charged: boolean;
};

// createQuote devuelve un resultado tipado (no lanza) porque el wizard necesita
// distinguir "sin créditos" (402 — mensaje amable, no un error boundary) de
// cualquier otra falla, y necesita el id de la cotización creada para redirigir.
export type CreateResult =
  | { ok: true; id: string }
  | { ok: false; status: number; message: string };

export async function createQuote(formData: FormData): Promise<CreateResult> {
  try {
    const q = await apiPost<Quote>("/api/quotes", {
      request: formData.get("request"),
      budget: formData.get("budget") || null,
      preferences: formData.get("preferences") || null,
    });
    revalidatePath("/quotes");
    return { ok: true, id: q.id };
  } catch (e) {
    const msg = String(e);
    const status = Number(/-> (\d+)/.exec(msg)?.[1] ?? 0);
    if (status === 402) {
      return { ok: false, status, message: "You're out of quote credits. Contact altavision to add more." };
    }
    return { ok: false, status, message: msg };
  }
}

export type EditableLine = Pick<
  QuoteLine,
  "kind" | "sku" | "description" | "qty" | "unit_price" | "list_price" | "image" | "discount_pct" | "note"
>;

export async function updateQuote(
  quoteId: string,
  fields: {
    lines: EditableLine[];
    client_name: string | null;
    client_company: string | null;
    client_email: string | null;
    client_phone: string | null;
    discount_pct: number;
    tax_rate: number;
    valid_until: string | null;
    terms: string | null;
    summary: string | null;
  },
): Promise<Quote> {
  const r = await apiPut<Quote>(`/api/quotes/${quoteId}`, fields);
  revalidatePath(`/quotes/${quoteId}`);
  revalidatePath("/quotes");
  return r;
}

export async function refineQuote(quoteId: string, instruction: string): Promise<Quote> {
  const r = await apiPost<Quote>(`/api/quotes/${quoteId}/refine`, { instruction });
  revalidatePath(`/quotes/${quoteId}`);
  return r;
}

export async function generateDocuments(quoteId: string): Promise<{ formats: string[] }> {
  const r = await apiPost<{ formats: string[] }>(`/api/quotes/${quoteId}/documents`, {});
  revalidatePath(`/quotes/${quoteId}`);
  return r;
}

// Devuelve base64 (un Server Action solo puede regresar datos serializables); el
// componente cliente arma el Blob y dispara la descarga — mismo patrón que
// app/admin/analitica/view.tsx con el CSV.
export async function downloadDocument(quoteId: string, fmt: "pdf" | "xlsx") {
  return apiGetBytes(`/api/quotes/${quoteId}/document?fmt=${fmt}`);
}

export type QuoteSettings = { quote_from: string | null; quote_tax_rate: number; quote_terms: string | null };

export async function updateQuoteSettings(formData: FormData): Promise<QuoteSettings> {
  const r = await apiPut<QuoteSettings>("/api/quotes/settings", {
    quote_from: formData.get("quote_from") || null,
    quote_tax_rate: Number(formData.get("quote_tax_rate") || 0),
    quote_terms: formData.get("quote_terms") || null,
  });
  revalidatePath("/quotes/settings");
  return r;
}
