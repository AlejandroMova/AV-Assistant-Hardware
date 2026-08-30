import Link from "next/link";
import { apiGet } from "@/lib/api";
import { createStore, createUser, updatePlan, updatePayment, updateStatus } from "../actions";

export const dynamic = "force-dynamic";

type User = { email: string; role: string; auth0_sub: string | null };
type Tenant = {
  id: string;
  name: string;
  slug: string;
  plan: string;
  status: string;
  last_payment_at: string | null; // M9
  next_due_at: string | null; // M9
  brand_logo_url: string | null; // M9 — reusa los campos de M5, solo lectura aquí
  brand_accent: string;
  brand_navbar_bg: string;
  brand_navbar_text: string;
  users: User[];
};
type Store = {
  id: string;
  name: string;
  location: string | null;
  language: string;
  qr_token: string;
  catalog_source: "csv" | "api"; // M9 — reusa el shape de M3
  catalog_updated_at: string | null;
  item_count: number;
};

const td: React.CSSProperties = { padding: "6px 10px", borderBottom: "1px solid #eee" };
const grid: React.CSSProperties = { display: "grid", gap: 8, maxWidth: 360 };

// M9 — mismo criterio que /admin/catalogo (M3): "hace X días", sin hora exacta.
function hace(iso: string | null): string {
  if (!iso) return "nunca";
  const dias = Math.floor((Date.now() - Date.parse(iso)) / 86_400_000);
  if (dias <= 0) return "hoy";
  if (dias === 1) return "hace 1 día";
  return `hace ${dias} días`;
}

export default async function TenantDetail({ params }: { params: { tid: string } }) {
  const { tid } = params;
  let tenant: Tenant | null = null;
  let stores: Store[] = [];
  let error = "";
  try {
    [tenant, stores] = await Promise.all([
      apiGet<Tenant>(`/api/admin/tenants/${tid}`),
      apiGet<Store[]>(`/api/admin/tenants/${tid}/stores`),
    ]);
  } catch (e) {
    error = String(e);
  }

  if (error || !tenant) {
    return (
      <main style={{ padding: 24, fontFamily: "system-ui, sans-serif" }}>
        <Link href="/superadmin">← Tenants</Link>
        <pre style={{ color: "#c00" }}>{error || "no encontrado"}</pre>
      </main>
    );
  }

  // .bind fija el tid; el <form> pasa el FormData como segundo argumento.
  const addStore = createStore.bind(null, tid);
  const addUser = createUser.bind(null, tid);
  const changePlan = updatePlan.bind(null, tid);
  const changePayment = updatePayment.bind(null, tid); // M9
  const changeStatus = updateStatus.bind(null, tid); // M9

  const suspended = tenant.status === "suspendido";
  const today = new Date().toISOString().slice(0, 10);
  const overdue = Boolean(tenant.next_due_at && tenant.next_due_at < today);

  return (
    <main style={{ padding: 24, fontFamily: "system-ui, sans-serif", maxWidth: 820 }}>
      <Link href="/superadmin">← Tenants</Link>
      <h1>{tenant.name}</h1>
      <p style={{ color: "#666" }}>
        {tenant.slug}.altavision.ai · plan {tenant.plan} ·{" "}
        {suspended ? (
          <span style={{ color: "#c0201c", fontWeight: 600 }}>suspendido</span>
        ) : (
          tenant.status
        )}
        {overdue && (
          <span
            style={{
              marginLeft: 8,
              padding: "1px 6px",
              borderRadius: 4,
              background: "#fecaca",
              color: "#991b1b",
              fontSize: 12,
            }}
          >
            pago vencido
          </span>
        )}
      </p>

      {/* M6: solo superadmin cambia el plan — backend enforcea, esto solo pide el nuevo valor */}
      <form action={changePlan} style={{ display: "flex", gap: 8, alignItems: "center", marginBottom: 16 }}>
        <label htmlFor="plan">Plan:</label>
        <select id="plan" name="plan" defaultValue={tenant.plan}>
          <option value="esencial">esencial</option>
          <option value="pro">pro</option>
          <option value="escala">escala</option>
        </select>
        <button type="submit">Guardar plan</button>
      </form>

      {/* M9: registro manual de pagos (sin Stripe) */}
      <form
        action={changePayment}
        style={{ display: "flex", gap: 8, alignItems: "center", marginBottom: 16, flexWrap: "wrap" }}
      >
        <label>
          Último pago{" "}
          <input type="date" name="last_payment_at" defaultValue={tenant.last_payment_at ?? ""} />
        </label>
        <label>
          Próximo vencimiento{" "}
          <input type="date" name="next_due_at" defaultValue={tenant.next_due_at ?? ""} />
        </label>
        <button type="submit">Guardar fechas</button>
      </form>

      {/* M9: suspender corta /chat con 403 ("Servicio no disponible") en vez del
          404 de un token borrado — ver db.load_store_by_token */}
      <form action={changeStatus} style={{ marginBottom: 24 }}>
        <input type="hidden" name="status" value={suspended ? "activo" : "suspendido"} />
        <button
          type="submit"
          style={{
            padding: "6px 12px",
            borderRadius: 6,
            border: "none",
            color: "#fff",
            background: suspended ? "#0a7a3d" : "#c0201c",
          }}
        >
          {suspended ? "Reactivar servicio" : "Suspender servicio"}
        </button>
      </form>

      {/* M9: campos de marca de M5, solo lectura — editarlos es un módulo de admin,
          no de superadmin (evitar impersonation con sesión real, ver "No construir"). */}
      <h2>Marca</h2>
      <div style={{ display: "flex", gap: 16, alignItems: "center", marginBottom: 24, flexWrap: "wrap" }}>
        {tenant.brand_logo_url ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={tenant.brand_logo_url} alt="" style={{ height: 36 }} />
        ) : (
          <span style={{ color: "#999" }}>sin logo</span>
        )}
        {([
          ["acento", tenant.brand_accent],
          ["navbar", tenant.brand_navbar_bg],
          ["texto navbar", tenant.brand_navbar_text],
        ] as const).map(([label, hex]) => (
          <span key={label} style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 14 }}>
            <span
              style={{
                width: 14,
                height: 14,
                borderRadius: 3,
                background: hex,
                border: "1px solid #ccc",
                display: "inline-block",
              }}
            />
            {label}: {hex}
          </span>
        ))}
      </div>

      <h2>Tiendas</h2>
      <table style={{ borderCollapse: "collapse", width: "100%", marginBottom: 8 }}>
        <thead>
          <tr style={{ textAlign: "left" }}>
            <th style={td}>Nombre</th>
            <th style={td}>Ubicación</th>
            <th style={td}>Idioma</th>
            <th style={td}>QR token</th>
            <th style={td}>Catálogo</th>
          </tr>
        </thead>
        <tbody>
          {stores.map((s) => (
            <tr key={s.id}>
              <td style={td}>{s.name}</td>
              <td style={td}>{s.location ?? "—"}</td>
              <td style={td}>{s.language}</td>
              <td style={{ ...td, fontFamily: "ui-monospace, monospace" }}>{s.qr_token}</td>
              <td style={td}>
                {s.catalog_source === "api"
                  ? "API — no configurado"
                  : `${s.item_count} productos · ${hace(s.catalog_updated_at)}`}
              </td>
            </tr>
          ))}
          {stores.length === 0 && (
            <tr>
              <td style={td} colSpan={5}>
                Sin tiendas.
              </td>
            </tr>
          )}
        </tbody>
      </table>

      {/* M9: vista de lectura reusando M4 (QR) y M7 (analítica), filtrada a este tenant */}
      <p style={{ marginBottom: 24 }}>
        <Link href={`/superadmin/qr?tenant=${tenant.slug}`}>QRs de esta cadena →</Link>
        {" · "}
        <Link href={`/superadmin/${tid}/analitica`}>Analítica →</Link>
      </p>

      <h3>Nueva tienda</h3>
      <form action={addStore} style={{ ...grid, marginBottom: 32 }}>
        <input name="name" placeholder="Nombre (Sucursal Centro)" required />
        <input name="location" placeholder="Ubicación" />
        <input name="language" placeholder="Idioma" defaultValue="Spanish (México)" />
        <textarea name="store_map" placeholder="Mapa de pasillos" rows={6} />
        <button type="submit">Crear tienda</button>
      </form>

      <h2>Usuarios</h2>
      <table style={{ borderCollapse: "collapse", width: "100%", marginBottom: 24 }}>
        <thead>
          <tr style={{ textAlign: "left" }}>
            <th style={td}>Email</th>
            <th style={td}>Rol</th>
            <th style={td}>Auth0</th>
          </tr>
        </thead>
        <tbody>
          {tenant.users.map((u) => (
            <tr key={u.email}>
              <td style={td}>{u.email}</td>
              <td style={td}>{u.role}</td>
              <td style={td}>{u.auth0_sub ? "enlazado" : "pendiente"}</td>
            </tr>
          ))}
          {tenant.users.length === 0 && (
            <tr>
              <td style={td} colSpan={3}>
                Sin usuarios.
              </td>
            </tr>
          )}
        </tbody>
      </table>

      <h3>Nuevo usuario admin</h3>
      <form action={addUser} style={grid}>
        <input name="email" type="email" placeholder="email@cliente.com" required />
        <button type="submit">Pre-autorizar</button>
      </form>
    </main>
  );
}
