import Link from "next/link";
import { ArrowLeft, BarChart3, QrCode, Store as StoreIcon, Users } from "lucide-react";
import { apiGet } from "@/lib/api";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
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

const selectClass =
  "h-9 rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-sm focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring";
const dateClass = selectClass;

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
      <div className="mx-auto max-w-4xl px-6 py-8 sm:px-8">
        <Link href="/superadmin" className="mb-4 inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground">
          <ArrowLeft className="h-3.5 w-3.5" /> Tenants
        </Link>
        <Alert variant="destructive">
          <AlertDescription className="font-mono text-xs">{error || "no encontrado"}</AlertDescription>
        </Alert>
      </div>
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
    <div className="mx-auto max-w-4xl px-6 py-8 sm:px-8">
      <Link href="/superadmin" className="mb-4 inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground">
        <ArrowLeft className="h-3.5 w-3.5" /> Tenants
      </Link>
      <h1 className="text-2xl font-semibold tracking-tight text-brand-ink">{tenant.name}</h1>
      <p className="mb-6 flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
        {tenant.slug}.altavision.ai · plan {tenant.plan} ·{" "}
        {suspended ? (
          <Badge variant="destructive">Suspendido</Badge>
        ) : (
          <Badge variant="success" className="capitalize">{tenant.status}</Badge>
        )}
        {overdue && <Badge variant="destructive">Pago vencido</Badge>}
      </p>

      <div className="mb-6 grid gap-4 sm:grid-cols-2">
        {/* M6: solo superadmin cambia el plan — backend enforcea, esto solo pide el nuevo valor */}
        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="text-sm text-muted-foreground">Plan</CardTitle>
          </CardHeader>
          <CardContent>
            <form action={changePlan} className="flex items-center gap-2">
              <select id="plan" name="plan" defaultValue={tenant.plan} className={selectClass}>
                <option value="esencial">esencial</option>
                <option value="pro">pro</option>
                <option value="escala">escala</option>
              </select>
              <Button type="submit" size="sm">Guardar plan</Button>
            </form>
          </CardContent>
        </Card>

        {/* M9: suspender corta /chat con 403 ("Servicio no disponible") en vez del
            404 de un token borrado — ver db.load_store_by_token */}
        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="text-sm text-muted-foreground">Servicio</CardTitle>
          </CardHeader>
          <CardContent>
            <form action={changeStatus}>
              <input type="hidden" name="status" value={suspended ? "activo" : "suspendido"} />
              <Button type="submit" variant={suspended ? "default" : "destructive"} size="sm">
                {suspended ? "Reactivar servicio" : "Suspender servicio"}
              </Button>
            </form>
          </CardContent>
        </Card>
      </div>

      {/* M9: registro manual de pagos (sin Stripe) */}
      <Card className="mb-6">
        <CardHeader className="pb-3">
          <CardTitle className="text-sm text-muted-foreground">Pagos</CardTitle>
        </CardHeader>
        <CardContent>
          <form action={changePayment} className="flex flex-wrap items-end gap-4">
            <label className="flex flex-col gap-1 text-sm">
              Último pago
              <input type="date" name="last_payment_at" defaultValue={tenant.last_payment_at ?? ""} className={dateClass} />
            </label>
            <label className="flex flex-col gap-1 text-sm">
              Próximo vencimiento
              <input type="date" name="next_due_at" defaultValue={tenant.next_due_at ?? ""} className={dateClass} />
            </label>
            <Button type="submit" size="sm">Guardar fechas</Button>
          </form>
        </CardContent>
      </Card>

      {/* M9: campos de marca de M5, solo lectura — editarlos es un módulo de admin,
          no de superadmin (evitar impersonation con sesión real, ver "No construir"). */}
      <Card className="mb-6">
        <CardHeader className="pb-3">
          <CardTitle className="text-sm text-muted-foreground">Marca</CardTitle>
        </CardHeader>
        <CardContent className="flex flex-wrap items-center gap-5">
          {tenant.brand_logo_url ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={tenant.brand_logo_url} alt="" className="h-9" />
          ) : (
            <span className="text-sm text-muted-foreground">sin logo</span>
          )}
          {([
            ["acento", tenant.brand_accent],
            ["navbar", tenant.brand_navbar_bg],
            ["texto navbar", tenant.brand_navbar_text],
          ] as const).map(([label, hex]) => (
            <span key={label} className="flex items-center gap-1.5 text-sm">
              <span className="inline-block h-3.5 w-3.5 rounded-sm border" style={{ background: hex }} />
              {label}: {hex}
            </span>
          ))}
        </CardContent>
      </Card>

      <h2 className="mb-2 mt-8 flex items-center gap-2 text-lg font-semibold text-brand-ink">
        <StoreIcon className="h-4 w-4 text-zinc-400" /> Tiendas
      </h2>
      <div className="mb-2 overflow-x-auto rounded-lg border">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Nombre</TableHead>
              <TableHead>Ubicación</TableHead>
              <TableHead>Idioma</TableHead>
              <TableHead>QR token</TableHead>
              <TableHead>Catálogo</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {stores.map((s) => (
              <TableRow key={s.id}>
                <TableCell>{s.name}</TableCell>
                <TableCell>{s.location ?? "—"}</TableCell>
                <TableCell>{s.language}</TableCell>
                <TableCell className="font-mono text-xs">{s.qr_token}</TableCell>
                <TableCell>
                  {s.catalog_source === "api"
                    ? "API — no configurado"
                    : `${s.item_count} productos · ${hace(s.catalog_updated_at)}`}
                </TableCell>
              </TableRow>
            ))}
            {stores.length === 0 && (
              <TableRow>
                <TableCell colSpan={5} className="text-muted-foreground">
                  Sin tiendas.
                </TableCell>
              </TableRow>
            )}
          </TableBody>
        </Table>
      </div>

      {/* M9: vista de lectura reusando M4 (QR) y M7 (analítica), filtrada a este tenant */}
      <p className="mb-6 flex flex-wrap gap-4 text-sm">
        <Link href={`/superadmin/qr?tenant=${tenant.slug}`} className="inline-flex items-center gap-1.5 text-accent-600 hover:underline">
          <QrCode className="h-3.5 w-3.5" /> QRs de esta cadena →
        </Link>
        <Link href={`/superadmin/${tid}/analitica`} className="inline-flex items-center gap-1.5 text-accent-600 hover:underline">
          <BarChart3 className="h-3.5 w-3.5" /> Analítica →
        </Link>
      </p>

      <Card className="mb-8">
        <CardHeader className="pb-3">
          <CardTitle className="text-base">Nueva tienda</CardTitle>
        </CardHeader>
        <CardContent>
          <form action={addStore} className="grid max-w-md gap-2.5">
            <Input name="name" placeholder="Nombre (Sucursal Centro)" required />
            <Input name="location" placeholder="Ubicación" />
            <Input name="language" placeholder="Idioma" defaultValue="Spanish (México)" />
            <Textarea name="store_map" placeholder="Mapa de pasillos" rows={6} />
            <Button type="submit" className="justify-self-start">Crear tienda</Button>
          </form>
        </CardContent>
      </Card>

      <h2 className="mb-2 flex items-center gap-2 text-lg font-semibold text-brand-ink">
        <Users className="h-4 w-4 text-zinc-400" /> Usuarios
      </h2>
      <div className="mb-6 overflow-x-auto rounded-lg border">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Email</TableHead>
              <TableHead>Rol</TableHead>
              <TableHead>Auth0</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {tenant.users.map((u) => (
              <TableRow key={u.email}>
                <TableCell>{u.email}</TableCell>
                <TableCell>{u.role}</TableCell>
                <TableCell>{u.auth0_sub ? "enlazado" : "pendiente"}</TableCell>
              </TableRow>
            ))}
            {tenant.users.length === 0 && (
              <TableRow>
                <TableCell colSpan={3} className="text-muted-foreground">
                  Sin usuarios.
                </TableCell>
              </TableRow>
            )}
          </TableBody>
        </Table>
      </div>

      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="text-base">Nuevo usuario admin</CardTitle>
        </CardHeader>
        <CardContent>
          <form action={addUser} className="grid max-w-md gap-2.5">
            <Input name="email" type="email" placeholder="email@cliente.com" required />
            <Button type="submit" className="justify-self-start">Pre-autorizar</Button>
          </form>
        </CardContent>
      </Card>
    </div>
  );
}
