import Link from "next/link";
import { apiGet } from "@/lib/api";
import { createTenant } from "./actions";

// M1: tabla de tenants + alta. Detalle (tiendas y usuarios) en /superadmin/[tid].
// ponytail: estilos inline como /admin/page.tsx — Tailwind/shadcn no están
// instalados y M1 no los necesita. Se agregan cuando una pantalla de admin real
// (M3/M5/M7) los pida.

export const dynamic = "force-dynamic";

type Tenant = {
  id: string;
  name: string;
  slug: string;
  plan: string;
  status: string;
  created_at: string;
};

const td: React.CSSProperties = { padding: "6px 10px", borderBottom: "1px solid #eee" };

export default async function SuperadminPage() {
  let tenants: Tenant[] = [];
  let error = "";
  try {
    tenants = await apiGet<Tenant[]>("/api/admin/tenants");
  } catch (e) {
    error = String(e);
  }

  return (
    <main style={{ padding: 24, fontFamily: "system-ui, sans-serif", maxWidth: 820 }}>
      <h1>Tenants</h1>
      <p>
        <Link href="/superadmin/qr">QRs por sucursal →</Link>
      </p>
      {error && <pre style={{ color: "#c00" }}>{error}</pre>}

      <table style={{ borderCollapse: "collapse", width: "100%", marginBottom: 32 }}>
        <thead>
          <tr style={{ textAlign: "left" }}>
            <th style={td}>Nombre</th>
            <th style={td}>Slug</th>
            <th style={td}>Plan</th>
            <th style={td}>Status</th>
          </tr>
        </thead>
        <tbody>
          {tenants.map((t) => (
            <tr key={t.id}>
              <td style={td}>
                <Link href={`/superadmin/${t.id}`}>{t.name}</Link>
              </td>
              <td style={td}>{t.slug}</td>
              <td style={td}>{t.plan}</td>
              <td style={td}>{t.status}</td>
            </tr>
          ))}
          {tenants.length === 0 && !error && (
            <tr>
              <td style={td} colSpan={4}>
                Sin tenants todavía.
              </td>
            </tr>
          )}
        </tbody>
      </table>

      <h2>Nuevo tenant</h2>
      <form action={createTenant} style={{ display: "grid", gap: 8, maxWidth: 360 }}>
        <input name="name" placeholder="Nombre (Ferretería Chiconcuac)" required />
        <input
          name="slug"
          placeholder="slug (chiconcuac)"
          pattern="[a-z0-9-]+"
          title="minúsculas, números y guiones"
          required
        />
        <select name="plan" defaultValue="esencial">
          <option value="esencial">esencial</option>
          <option value="pro">pro</option>
          <option value="escala">escala</option>
        </select>
        <button type="submit">Crear</button>
      </form>
    </main>
  );
}
