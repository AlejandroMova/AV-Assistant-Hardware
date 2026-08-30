import { apiGet } from "@/lib/api";

// M0 termina aquí: login (o stub) -> esta página muestra el JSON de /api/me.
// Las pantallas de producto son M1+.
export default async function AdminPage() {
  let body: string;
  try {
    body = JSON.stringify(await apiGet("/api/me"), null, 2);
  } catch (e) {
    body = String(e);
  }
  return (
    <main style={{ padding: 24, fontFamily: "ui-monospace, monospace" }}>
      <h1>/api/me</h1>
      <pre>{body}</pre>
      <p style={{ fontFamily: "system-ui, sans-serif" }}>
        <a href="/admin/catalogo">Catálogo →</a>
        {" · "}
        <a href="/admin/marca">Marca →</a>
      </p>
      {process.env.AUTH0_ISSUER_BASE_URL ? (
        <a href="/api/auth/logout">Cerrar sesión</a>
      ) : (
        <p style={{ color: "#888" }}>Auth0 en stub — identidad vía DEV_AUTH_EMAIL.</p>
      )}
    </main>
  );
}
