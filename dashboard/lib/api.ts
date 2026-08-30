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

// Sube el CSV crudo (text/csv). NO lanza en 4xx: el 400 de M3 trae los warnings
// que la pantalla necesita mostrar. Devuelve status + cuerpo parseado.
export async function apiUpload<T = unknown>(
  path: string,
  body: ArrayBuffer,
): Promise<{ status: number; data: T }> {
  const res = await fetch(`${API_URL}${path}`, {
    method: "POST",
    headers: { ...(await authHeaders()), "Content-Type": "text/csv" },
    body,
    cache: "no-store",
  });
  const data = (await res.json().catch(() => ({}))) as T;
  return { status: res.status, data };
}
