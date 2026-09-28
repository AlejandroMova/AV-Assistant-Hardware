import { getAccessToken } from "@auth0/nextjs-auth0";

// .replace: un API_URL con "/" al final (footgun clásico en Vercel) haría
// fetch("https://backend//api/me") y Starlette responde 404 a la doble barra.
const API_URL = (process.env.API_URL ?? "http://localhost:8000").replace(/\/+$/, "");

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

// A dónde cae el usuario tras autenticarse: superadmin -> /superadmin, tenant
// con la feature `quoting` -> /quotes, resto -> /admin. Lo deciden app/page.tsx
// y app/login/page.tsx; el rol/plan salen de /api/me (la fila `users`+`tenants`),
// nunca del request. Si /api/me falla, /admin.
export async function landingPath(): Promise<string> {
  try {
    const me = await apiGet<{ role: string; features?: string[] }>("/api/me");
    if (me.role === "superadmin") return "/superadmin";
    // Empleado (rol "user"): solo el tablero de órdenes, ni catálogo/marca ni
    // cotizaciones — ver auth.require_admin en el backend.
    if (me.role === "user") return "/ordenes";
    if (me.features?.includes("quoting")) return "/quotes";
    return "/admin";
  } catch {
    return "/admin";
  }
}

// La URL del backend, para lo que el navegador llama directo (subir PDFs de fichas: ver
// app/superadmin/documentos). Tiene que ser pública (la misma que usa chat.html).
export function urlDelBackend(): string {
  return API_URL;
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

// DELETE sin body — el endpoint responde 204 (borrar un store_asset), así que no
// hay nada que parsear como JSON.
export async function apiDelete(path: string): Promise<void> {
  const res = await fetch(`${API_URL}${path}`, {
    method: "DELETE",
    headers: await authHeaders(),
    cache: "no-store",
  });
  if (!res.ok) throw new Error(`${path} -> ${res.status} ${await res.text()}`);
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

// Q3 — descarga binaria (PDF/XLSX de una cotización). Devuelve base64 porque un
// Server Action solo puede regresarle al client component datos serializables;
// el cliente arma el Blob y dispara la descarga, mismo patrón que
// app/admin/analitica/view.tsx con el CSV.
export async function apiGetBytes(
  path: string,
): Promise<{ base64: string; filename: string | null; contentType: string | null }> {
  const res = await fetch(`${API_URL}${path}`, {
    headers: await authHeaders(),
    cache: "no-store",
  });
  if (!res.ok) throw new Error(`${path} -> ${res.status} ${await res.text()}`);
  const cd = res.headers.get("content-disposition") ?? "";
  const filename = /filename="([^"]+)"/.exec(cd)?.[1] ?? null;
  const buf = Buffer.from(await res.arrayBuffer());
  return { base64: buf.toString("base64"), filename, contentType: res.headers.get("content-type") };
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
