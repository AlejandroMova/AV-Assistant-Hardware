import Link from "next/link";
import { apiGet } from "@/lib/api";
import { createStore, createUser, updatePlan } from "../actions";

export const dynamic = "force-dynamic";

type User = { email: string; role: string; auth0_sub: string | null };
type Tenant = {
  id: string;
  name: string;
  slug: string;
  plan: string;
  status: string;
  users: User[];
};
type Store = {
  id: string;
  name: string;
  location: string | null;
  language: string;
  qr_token: string;
};

const td: React.CSSProperties = { padding: "6px 10px", borderBottom: "1px solid #eee" };
const grid: React.CSSProperties = { display: "grid", gap: 8, maxWidth: 360 };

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

  return (
    <main style={{ padding: 24, fontFamily: "system-ui, sans-serif", maxWidth: 820 }}>
      <Link href="/superadmin">← Tenants</Link>
      <h1>{tenant.name}</h1>
      <p style={{ color: "#666" }}>
        {tenant.slug}.altavision.ai · plan {tenant.plan} · {tenant.status}
      </p>

      {/* M6: solo superadmin cambia el plan — backend enforcea, esto solo pide el nuevo valor */}
      <form action={changePlan} style={{ display: "flex", gap: 8, alignItems: "center", marginBottom: 24 }}>
        <label htmlFor="plan">Plan:</label>
        <select id="plan" name="plan" defaultValue={tenant.plan}>
          <option value="esencial">esencial</option>
          <option value="pro">pro</option>
          <option value="escala">escala</option>
        </select>
        <button type="submit">Guardar plan</button>
      </form>

      <h2>Tiendas</h2>
      <table style={{ borderCollapse: "collapse", width: "100%", marginBottom: 24 }}>
        <thead>
          <tr style={{ textAlign: "left" }}>
            <th style={td}>Nombre</th>
            <th style={td}>Ubicación</th>
            <th style={td}>Idioma</th>
            <th style={td}>QR token</th>
          </tr>
        </thead>
        <tbody>
          {stores.map((s) => (
            <tr key={s.id}>
              <td style={td}>{s.name}</td>
              <td style={td}>{s.location ?? "—"}</td>
              <td style={td}>{s.language}</td>
              <td style={{ ...td, fontFamily: "ui-monospace, monospace" }}>{s.qr_token}</td>
            </tr>
          ))}
          {stores.length === 0 && (
            <tr>
              <td style={td} colSpan={4}>
                Sin tiendas.
              </td>
            </tr>
          )}
        </tbody>
      </table>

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
