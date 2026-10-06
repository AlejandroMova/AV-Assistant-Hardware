import Link from "next/link";
import { Building2, QrCode, Store as StoreIcon, ChevronRight } from "lucide-react";
import { apiGet } from "@/lib/api";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { createTenant, createSuperadmin } from "./actions";

// M1: cuadrícula de tenants (M10 redo: antes era una tabla) + alta. Detalle
// (tiendas y usuarios) en /superadmin/[tid].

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
  credits: number; // Q2 (solo aplica a plan quoting)
  features: string[]; // Q2 — qué producto trae, para no gatear por nombre de plan
  online_enabled: boolean; // M14 — asistente en línea, se prende por tenant
  created_at: string;
};

// M6: GET /api/usage — conversaciones del mes por tienda contra el límite del plan.
type Usage = { tenant_id: string; conversaciones: number; limite: number; pct: number };

const selectClass =
  "h-9 rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-sm focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring";

// M10 (redo) — un color de plan por nivel, mismo criterio que PLAN_COLORS de
// AV-Platform/frontend/src/pages/superadmin/SuperAdminDashboards.jsx: la
// tarjeta se lee de un vistazo sin abrir el detalle.
const PLAN_BADGE: Record<string, string> = {
  esencial: "bg-muted text-muted-foreground",
  pro: "bg-accent-50 text-accent-700",
  escala: "bg-success-50 text-success-700",
  quoting: "bg-warning-50 text-warning-700",
  en_linea: "bg-primary/10 text-primary",
};

function TenantCard({ tenant, pct, overdue }: { tenant: Tenant; pct: number; overdue: boolean }) {
  const suspended = tenant.status === "suspendido";
  return (
    <Card className="flex flex-col gap-4 p-5 transition-shadow hover:shadow-soft-md">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <Link href={`/superadmin/${tenant.id}`} className="truncate text-sm font-semibold text-foreground hover:underline">
            {tenant.name}
          </Link>
          {/* El subdominio <slug>.altavision.ai es la entrada del asistente QR
              (chat.html) — un tenant de quoting no tiene esa puerta, así que
              mostrarlo ahí implicaría un link que no existe. */}
          {(tenant.features.includes("assistant") || tenant.online_enabled) && (
            <p className="truncate text-xs text-muted-foreground">
              {tenant.slug}.altavision.ai{tenant.online_enabled && " · en línea"}
            </p>
          )}
        </div>
        <span
          className={`shrink-0 rounded-md px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${PLAN_BADGE[tenant.plan] ?? "bg-muted text-muted-foreground"}`}
        >
          {tenant.plan}
        </span>
      </div>

      <div className="grid grid-cols-3 gap-2">
        <div className="flex flex-col items-center gap-1 rounded-lg bg-muted p-2.5">
          <StoreIcon className="h-3.5 w-3.5 text-muted-foreground" />
          <p className="text-base font-bold leading-none text-foreground">{tenant.store_count}</p>
          <p className="text-center text-[10px] text-muted-foreground">Tiendas</p>
        </div>
        <div className="flex flex-col items-center gap-1 rounded-lg bg-muted p-2.5">
          {tenant.plan === "quoting" ? (
            <>
              <p className="text-base font-bold leading-none text-foreground">{tenant.credits}</p>
              <p className="text-center text-[10px] text-muted-foreground">Credits</p>
            </>
          ) : (
            <>
              <p className="text-base font-bold leading-none text-foreground">{pct.toFixed(0)}%</p>
              <p className="text-center text-[10px] text-muted-foreground">Uso del mes</p>
            </>
          )}
        </div>
        <div className="flex flex-col items-center gap-1 rounded-lg bg-muted p-2.5">
          <p className="text-center text-[11px] font-semibold leading-tight text-foreground">
            {tenant.next_due_at ?? "—"}
          </p>
          <p className="text-center text-[10px] text-muted-foreground">Próximo pago</p>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        {suspended ? (
          <Badge variant="destructive">Suspendido</Badge>
        ) : (
          <Badge variant="success" className="capitalize">
            {tenant.status}
          </Badge>
        )}
        {pct >= 80 && <Badge variant="warning">Cerca del límite</Badge>}
        {overdue && <Badge variant="destructive">Pago vencido</Badge>}
      </div>

      <Link
        href={`/superadmin/${tenant.id}`}
        className="mt-auto flex items-center justify-center gap-1 rounded-lg border py-1.5 text-xs font-medium text-primary hover:bg-accent"
      >
        Ver detalle <ChevronRight className="h-3.5 w-3.5" />
      </Link>
    </Card>
  );
}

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
    <div className="mx-auto max-w-6xl px-6 py-8 sm:px-8">
      <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-primary/10 text-primary">
            <Building2 className="h-5 w-5" />
          </div>
          <div>
            <h1 className="font-display text-2xl font-semibold tracking-tight text-foreground">Tenants</h1>
            <p className="text-sm text-muted-foreground">{tenants.length} {tenants.length === 1 ? "cliente" : "clientes"}</p>
          </div>
        </div>
        <Link href="/superadmin/qr" className="inline-flex items-center gap-1.5 text-sm text-primary hover:underline">
          <QrCode className="h-4 w-4" /> QRs por sucursal
        </Link>
      </div>
      {error && (
        <Alert variant="destructive" className="mb-6">
          <AlertDescription className="font-mono text-xs">{error}</AlertDescription>
        </Alert>
      )}

      {tenants.length === 0 && !error ? (
        <p className="mb-8 text-sm text-muted-foreground">Sin tenants todavía.</p>
      ) : (
        <div className="mb-8 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {tenants.map((t) => (
            <TenantCard
              key={t.id}
              tenant={t}
              pct={maxPctByTenant.get(t.id) ?? 0}
              overdue={Boolean(t.next_due_at && t.next_due_at < today)}
            />
          ))}
        </div>
      )}

      <div className="grid gap-6 sm:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="text-lg">Nuevo tenant</CardTitle>
          </CardHeader>
          <CardContent>
            <form action={createTenant} className="grid gap-2.5">
              <Input name="name" placeholder="Nombre (Ferretería Chiconcuac)" required />
              <Input
                name="slug"
                placeholder="slug (chiconcuac)"
                pattern="[a-z0-9-]+"
                title="minúsculas, números y guiones"
                required
              />
              <select name="plan" defaultValue="esencial" className={selectClass}>
                <option value="esencial">esencial</option>
                <option value="pro">pro</option>
                <option value="escala">escala</option>
                <option value="quoting">quoting</option>
                <option value="en_linea">solo en línea</option>
              </select>
              <Button type="submit" className="justify-self-start">
                Crear
              </Button>
            </form>
          </CardContent>
        </Card>

        {/* M9: alta de un usuario superadmin (sin tenant) — la pre-autorización de
            M0, para dar de alta a otra persona de altavision. Un admin de tenant se
            da de alta desde /superadmin/{tid}. */}
        <Card>
          <CardHeader>
            <CardTitle className="text-lg">Nuevo superadmin</CardTitle>
          </CardHeader>
          <CardContent>
            <form action={createSuperadmin} className="flex gap-2">
              <Input name="email" type="email" placeholder="email@altavision.ai" required />
              <Button type="submit">Pre-autorizar</Button>
            </form>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
