import { getAccessToken } from "@auth0/nextjs-auth0";

const API_URL = process.env.API_URL ?? "http://localhost:8000";

// Con Auth0 configurado adjunta el access token; en dev (stub) manda X-Dev-Email
// y el backend lo acepta por DEV_AUTH_BYPASS.
async function authHeaders(): Promise<Record<string, string>> {
  if (process.env.AUTH0_ISSUER_BASE_URL) {
    const { accessToken } = await getAccessToken();
    return { Authorization: `Bearer ${accessToken}` };
  }
  if (process.env.DEV_AUTH_EMAIL) return { "X-Dev-Email": process.env.DEV_AUTH_EMAIL };
  return {};
}

// A dónde cae el usuario tras autenticarse: superadmin -> /superadmin, resto
// -> /admin. Lo deciden app/page.tsx y app/login/page.tsx; el rol sale de
// /api/me (la fila `users`), nunca del request. Si /api/me falla, /admin.
export async function landingPath(): Promise<string> {
  try {
    const me = await apiGet<{ role: string }>("/api/me");
    return me.role === "superadmin" ? "/superadmin" : "/admin";
  } catch {
    return "/admin";
  }
}

export async function apiGet<T = unknown>(path: string): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, {
    headers: await authHeaders(),
    cache: "no-store",
  });
  if (!res.ok) throw new Error(`${path} -> ${res.status} ${await res.text()}`);
  return res.json() as Promise<T>;
}

export async function apiPost<T = unknown>(path: string, body: unknown): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, {
    method: "POST",
    headers: { ...(await authHeaders()), "Content-Type": "application/json" },
    body: JSON.stringify(body),
    cache: "no-store",
  });
  if (!res.ok) throw new Error(`${path} -> ${res.status} ${await res.text()}`);
  return res.json() as Promise<T>;
}

// M5: PUT JSON — mismo contrato que apiPost, verbo distinto.
export async function apiPut<T = unknown>(path: string, body: unknown): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, {
    method: "PUT",
    headers: { ...(await authHeaders()), "Content-Type": "application/json" },
    body: JSON.stringify(body),
    cache: "no-store",
  });
  if (!res.ok) throw new Error(`${path} -> ${res.status} ${await res.text()}`);
  return res.json() as Promise<T>;
}

// M7: como apiGet, pero para una respuesta de texto (el CSV de /api/analytics) en vez
// de JSON. Devuelve también el filename del Content-Disposition, si vino.
export async function apiGetText(
  path: string,
): Promise<{ text: string; filename: string | null }> {
  const res = await fetch(`${API_URL}${path}`, {
    headers: await authHeaders(),
    cache: "no-store",
  });
  if (!res.ok) throw new Error(`${path} -> ${res.status} ${await res.text()}`);
  const cd = res.headers.get("content-disposition") ?? "";
  const filename = /filename="([^"]+)"/.exec(cd)?.[1] ?? null;
  return { text: await res.text(), filename };
}

// Sube un archivo crudo (sin multipart). NO lanza en 4xx: el 400/413 trae el detalle
// que la pantalla necesita mostrar (warnings del CSV en M3, o el motivo en M5).
// contentType default 'text/csv' por compatibilidad con las llamadas de M3.
export async function apiUpload<T = unknown>(
  path: string,
  body: ArrayBuffer,
  contentType = "text/csv",
): Promise<{ status: number; data: T }> {
  const res = await fetch(`${API_URL}${path}`, {
    method: "POST",
    headers: { ...(await authHeaders()), "Content-Type": contentType },
    body,
    cache: "no-store",
  });
  const data = (await res.json().catch(() => ({}))) as T;
  return { status: res.status, data };
}
