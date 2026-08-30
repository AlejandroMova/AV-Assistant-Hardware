import { apiGet } from "@/lib/api";

// M0 termina aquí: login (o stub) -> esta página muestra el JSON de /api/me.
// Las pantallas de producto son M1+.

// M6: consumo de conversaciones del mes de cada tienda del tenant, contra el
// límite de su plan. El admin solo VE esto — el que sube de plan es el superadmin
// (/superadmin/[tid]).
type Me = { email: string; role: string; tenant: string | null; plan: string | null; features: string[] };
type Usage = { store_name: string; mes: string; conversaciones: number; limite: number; pct: number };

export default async function AdminPage() {
  let me: Me | null = null;
  let usage: Usage[] = [];
  let body = "";
  try {
    me = await apiGet<Me>("/api/me");
    if (me.tenant) usage = await apiGet<Usage[]>("/api/usage");
  } catch (e) {
    body = String(e);
  }

  return (
    <main style={{ padding: 24, fontFamily: "system-ui, sans-serif", maxWidth: 720 }}>
      <h1>Panel</h1>
      {body && <pre style={{ color: "#c00" }}>{body}</pre>}

      {me?.tenant && (
        <section style={{ marginBottom: 24, padding: 16, border: "1px solid #eee", borderRadius: 8 }}>
          <h2 style={{ marginTop: 0 }}>
            Plan: {me.plan} — {me.tenant}
          </h2>
          <p style={{ color: "#666" }}>Features activas: {me.features.join(", ") || "ninguna"}</p>
          <a
            href={`mailto:ventas@altavision.ai?subject=${encodeURIComponent(
              `Subir de plan — ${me.tenant}`,
            )}`}
            style={{
              display: "inline-block",
              padding: "6px 12px",
              background: "#091147",
              color: "#fff",
              borderRadius: 6,
              textDecoration: "none",
            }}
          >
            Contactar ventas
          </a>

          {usage.length > 0 && (
            <>
              <h3>Consumo de {usage[0].mes}</h3>
              <table style={{ borderCollapse: "collapse", width: "100%" }}>
                <thead>
                  <tr style={{ textAlign: "left" }}>
                    <th style={{ padding: "4px 8px" }}>Tienda</th>
                    <th style={{ padding: "4px 8px" }}>Conversaciones</th>
                    <th style={{ padding: "4px 8px" }}>Límite</th>
                    <th style={{ padding: "4px 8px" }}>%</th>
                  </tr>
                </thead>
                <tbody>
                  {usage.map((u) => (
                    <tr key={u.store_name}>
                      <td style={{ padding: "4px 8px" }}>{u.store_name}</td>
                      <td style={{ padding: "4px 8px" }}>{u.conversaciones}</td>
                      <td style={{ padding: "4px 8px" }}>{u.limite}</td>
                      <td style={{ padding: "4px 8px" }}>{u.pct}%</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          )}
        </section>
      )}

      <details>
        <summary style={{ cursor: "pointer", color: "#888" }}>/api/me (crudo)</summary>
        <pre>{JSON.stringify(me, null, 2)}</pre>
      </details>

      <p>
        <a href="/admin/catalogo">Catálogo →</a>
        {" · "}
        <a href="/admin/marca">Marca →</a>
        {" · "}
        <a href="/admin/analitica">Analítica →</a>
      </p>
      {process.env.AUTH0_ISSUER_BASE_URL ? (
        <a href="/api/auth/logout">Cerrar sesión</a>
      ) : (
        <p style={{ color: "#888" }}>Auth0 en stub — identidad vía DEV_AUTH_EMAIL.</p>
      )}
    </main>
  );
}
