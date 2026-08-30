import Link from "next/link";
import { QrCode } from "lucide-react";
import { apiGet } from "@/lib/api";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { createTenant, createSuperadmin } from "./actions";

// M1: tabla de tenants + alta. Detalle (tiendas y usuarios) en /superadmin/[tid].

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

const selectClass =
  "h-9 rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-sm focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring";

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
    <main className="mx-auto max-w-4xl p-8">
      <div className="mb-6 flex items-center justify-between">
        <h1 className="text-2xl font-semibold tracking-tight text-brand-ink">Tenants</h1>
        <Link href="/superadmin/qr" className="inline-flex items-center gap-1.5 text-sm text-primary hover:underline">
          <QrCode className="h-4 w-4" /> QRs por sucursal →
        </Link>
      </div>
      {error && (
        <Alert variant="destructive" className="mb-6">
          <AlertDescription className="font-mono text-xs">{error}</AlertDescription>
        </Alert>
      )}

      <div className="mb-8 overflow-x-auto rounded-lg border">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Nombre</TableHead>
              <TableHead>Slug</TableHead>
              <TableHead>Plan</TableHead>
              <TableHead>Status</TableHead>
              <TableHead>Tiendas</TableHead>
              <TableHead>Uso del mes</TableHead>
              <TableHead>Próximo pago</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {tenants.map((t) => {
              const pct = maxPctByTenant.get(t.id) ?? 0;
              const overdue = Boolean(t.next_due_at && t.next_due_at < today);
              return (
                <TableRow key={t.id}>
                  <TableCell>
                    <Link href={`/superadmin/${t.id}`} className="font-medium text-primary hover:underline">
                      {t.name}
                    </Link>
                  </TableCell>
                  <TableCell className="font-mono text-xs text-muted-foreground">{t.slug}</TableCell>
                  <TableCell className="capitalize">{t.plan}</TableCell>
                  <TableCell>
                    {t.status === "suspendido" ? (
                      <Badge variant="destructive">suspendido</Badge>
                    ) : (
                      t.status
                    )}
                  </TableCell>
                  <TableCell>{t.store_count}</TableCell>
                  <TableCell>
                    {pct.toFixed(0)}%
                    {pct >= 80 && (
                      <Badge className="ml-2 border-transparent bg-amber-200 text-amber-900 hover:bg-amber-200">
                        cerca del límite
                      </Badge>
                    )}
                  </TableCell>
                  <TableCell>
                    {t.next_due_at ?? "—"}
                    {overdue && (
                      <Badge variant="destructive" className="ml-2">
                        pago vencido
                      </Badge>
                    )}
                  </TableCell>
                </TableRow>
              );
            })}
            {tenants.length === 0 && !error && (
              <TableRow>
                <TableCell colSpan={7} className="text-muted-foreground">
                  Sin tenants todavía.
                </TableCell>
              </TableRow>
            )}
          </TableBody>
        </Table>
      </div>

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
    </main>
  );
}
