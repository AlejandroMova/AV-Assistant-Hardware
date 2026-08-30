"use server";

import { apiGet, apiGetText } from "@/lib/api";

// M7 — igual que catalogo/marca: el fetch con el access token corre en el server,
// la pantalla (client component) solo llama estas acciones.

export type Bucket = { query: string; count: number };
export type CategoryBucket = { category: string; count: number };
export type HourBucket = { dow: number; hour: number; count: number };
export type DayBucket = { day: string; conversations: number; messages: number };

export type AnalyticsData = {
  store_id: string;
  store_name: string;
  from: string;
  to: string;
  analytics_advanced: boolean;
  top_searches: Bucket[];
  zero_results: Bucket[] | null;
  peak_hours: HourBucket[];
  categories: CategoryBucket[];
  volume: DayBucket[];
};

function qs(storeId: string, from: string, to: string, extra?: Record<string, string>) {
  return new URLSearchParams({ store_id: storeId, from, to, ...extra }).toString();
}

export async function fetchAnalytics(
  storeId: string,
  from: string,
  to: string,
): Promise<{ data?: AnalyticsData; error?: string }> {
  try {
    return { data: await apiGet<AnalyticsData>(`/api/analytics?${qs(storeId, from, to)}`) };
  } catch (e) {
    return { error: String(e) };
  }
}

export async function exportCsv(
  storeId: string,
  from: string,
  to: string,
): Promise<{ csv?: string; filename?: string; error?: string }> {
  try {
    const { text, filename } = await apiGetText(
      `/api/analytics?${qs(storeId, from, to, { format: "csv" })}`,
    );
    return { csv: text, filename: filename ?? "analitica.csv" };
  } catch (e) {
    return { error: String(e) };
  }
}
