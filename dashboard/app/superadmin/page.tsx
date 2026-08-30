import Link from "next/link";
import { apiGet } from "@/lib/api";
import { createTenant, createSuperadmin } from "./actions";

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
  last_payment_at: string | null;
  next_due_at: string | null;
  store_count: number; // M9
  created_at: string;
};

// M6: GET /api/usage — conversaciones del mes por tienda contra el límite del plan.
type Usage = { tenant_id: string; conversaciones: number; limite: number; pct: number };

const td: React.CSSProperties = { padding: "6px 10px", borderBottom: "1px solid #eee" };

export default async function SuperadminPage() {
  let tenants: Tenant[] = [];
  let usage: Usage[] = [];
  let error = "";
  try {
    [tenants, usage] = await Promise.all([
      apiGet<Tenant[]>("/api/admin/tenants"),
      apiGet<Usage[]>("/api/usage"),
    ]);
  } catch (e) {
    error = String(e);
  }

  // Un tenant puede tener varias tiendas; el badge de "cerca del límite" es la
  // señal de venta (M6), así que se dispara con la tienda más cargada, no el
  // promedio — una sola sucursal al tope ya es motivo de llamada.
  const maxPctByTenant = new Map<string, number>();
  for (const u of usage) {
    maxPctByTenant.set(u.tenant_id, Math.max(maxPctByTenant.get(u.tenant_id) ?? 0, u.pct));
  }

  // M9: badge rojo de "pago vencido" — comparación de strings ISO (YYYY-MM-DD)
  // funciona igual que comparar fechas, sin parsear nada.
  const today = new Date().toISOString().slice(0, 10);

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
            <th style={td}>Tiendas</th>
            <th style={td}>Uso del mes</th>
            <th style={td}>Próximo pago</th>
          </tr>
        </thead>
        <tbody>
          {tenants.map((t) => {
            const pct = maxPctByTenant.get(t.id) ?? 0;
            const overdue = Boolean(t.next_due_at && t.next_due_at < today);
            return (
              <tr key={t.id}>
                <td style={td}>
                  <Link href={`/superadmin/${t.id}`}>{t.name}</Link>
                </td>
                <td style={td}>{t.slug}</td>
                <td style={td}>{t.plan}</td>
                <td style={td}>
                  {t.status === "suspendido" ? (
                    <span style={{ color: "#c0201c", fontWeight: 600 }}>suspendido</span>
                  ) : (
                    t.status
                  )}
                </td>
                <td style={td}>{t.store_count}</td>
                <td style={td}>
                  {pct.toFixed(0)}%
                  {pct >= 80 && (
                    <span
                      style={{
                        marginLeft: 8,
                        padding: "1px 6px",
                        borderRadius: 4,
                        background: "#fde68a",
                        color: "#92400e",
                        fontSize: 12,
                      }}
                    >
                      cerca del límite
                    </span>
                  )}
                </td>
                <td style={td}>
                  {t.next_due_at ?? "—"}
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
                </td>
              </tr>
            );
          })}
          {tenants.length === 0 && !error && (
            <tr>
              <td style={td} colSpan={7}>
                Sin tenants todavía.
              </td>
            </tr>
          )}
        </tbody>
      </table>

      <h2>Nuevo tenant</h2>
      <form action={createTenant} style={{ display: "grid", gap: 8, maxWidth: 360, marginBottom: 32 }}>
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

      {/* M9: alta de un usuario superadmin (sin tenant) — la pre-autorización de
          M0, para dar de alta a otra persona de altavision. Un admin de tenant se
          da de alta desde /superadmin/{tid}. */}
      <h2>Nuevo superadmin</h2>
      <form action={createSuperadmin} style={{ display: "flex", gap: 8, maxWidth: 360 }}>
        <input name="email" type="email" placeholder="email@altavision.ai" required />
        <button type="submit">Pre-autorizar</button>
      </form>
    </main>
  );
}
