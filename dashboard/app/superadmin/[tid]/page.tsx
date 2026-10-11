import { Fragment } from "react";
import Link from "next/link";
import { ArrowLeft, BarChart3, CreditCard, Globe, Package, Palette, QrCode, Store as StoreIcon, Users } from "lucide-react";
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
import { ClearErrorParam } from "./clear-error-param";
import { createStore, createUser, deleteUser, updatePlan, updateStatus, updateCredits, updateUserStores } from "../actions";

export const dynamic = "force-dynamic";

type User = { email: string; role: string; auth0_sub: string | null; store_names: string[]; store_ids: string[]; all_stores: boolean };
type Tenant = {
  id: string;
  name: string;
  slug: string;
  plan: string;
  status: string;
  last_payment_at: string | null; // M9
  next_due_at: string | null; // M9
  credits: number; // Q2
  monthly_credits: number | null; // Q2
  features: string[]; // Q2 — qué producto trae, para no gatear por nombre de plan
  users: User[];
  // M14 — asistente en línea: producto aparte, se prende aquí (no por plan).
  online_enabled: boolean;
  online_conv_limit: number | null;
  online: { id: string; qr_token: string; conversaciones: number } | null;
};
type Store = {
  id: string;
  name: string;
  location: string | null;
  language: string;
  qr_token: string;
  kind: "tienda" | "online";
};

// «Todas» = el usuario ve también las tiendas que se creen después (ver
// schema/024). Con «Todas» prendido las casillas individuales se ignoran.
function StoreChecks({ stores, checked }: { stores: Store[]; checked?: User }) {
  return (
    <>
      {stores.length === 0 && <p className="text-muted-foreground">Crea una tienda primero.</p>}
      <label className="flex items-center gap-2 font-medium">
        <input type="checkbox" name="all_stores" defaultChecked={checked?.all_stores} />
        Todas las tiendas (incluye las nuevas)
      </label>
      {stores.map((s) => (
        <label key={s.id} className="flex items-center gap-2">
          <input
            type="checkbox"
            name="store_ids"
            value={s.id}
            defaultChecked={checked?.store_ids?.includes(s.id)}
          />
          {s.name} <span className="text-muted-foreground">({s.language})</span>
        </label>
      ))}
    </>
  );
}

const selectClass =
  "h-9 rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-sm focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring";
const dateClass = selectClass;

export default async function TenantDetail({
  params,
  searchParams,
}: {
  params: { tid: string };
  searchParams: { error?: string; edit?: string; edit_error?: string };
}) {
  const { tid } = params;
  const editing = searchParams.edit;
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
  const changeStatus = updateStatus.bind(null, tid); // M9
  const changeCredits = updateCredits.bind(null, tid); // Q2

  const suspended = tenant.status === "suspendido";
  const today = new Date().toISOString().slice(0, 10);
  const overdue = Boolean(tenant.next_due_at && tenant.next_due_at < today);
  // El QR, el mapa de pasillos y sus pantallas de análisis/carteles son del
  // ASISTENTE (entra por QR/subdominio) — un tenant de quoting no tiene esa
  // puerta y mostrárselos es UI de un producto que no compró.
  const hasAssistant = tenant.features.includes("assistant");

  return (
    <div className="mx-auto max-w-4xl px-6 py-8 sm:px-8">
      <Link href="/superadmin" className="mb-4 inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground">
        <ArrowLeft className="h-3.5 w-3.5" /> Tenants
      </Link>
      <h1 className="font-display text-2xl font-semibold tracking-tight text-foreground">{tenant.name}</h1>
      <div className="mb-6 flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
        {hasAssistant && `${tenant.slug}.altavision.ai · `}plan {tenant.plan} ·{" "}
        {suspended ? (
          <Badge variant="destructive">Suspendido</Badge>
        ) : (
          <Badge variant="success" className="capitalize">{tenant.status}</Badge>
        )}
        {overdue && <Badge variant="destructive">Pago vencido</Badge>}
      </div>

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
                <option value="quoting">quoting</option>
                <option value="en_linea">solo en línea</option>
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

      {/* Q2 — créditos de cotización, solo para tenants del plan quoting. Set-
          semantics: el form manda el saldo completo, no un delta. monthly_credits
          vacío -> null -> apaga la mesada (cuenta demo). */}
      {tenant.plan === "quoting" && (
        <Card className="mb-6">
          <CardHeader className="pb-3">
            <CardTitle className="text-sm text-muted-foreground">Quote credits</CardTitle>
          </CardHeader>
          <CardContent>
            <form action={changeCredits} className="flex flex-wrap items-end gap-4">
              <label className="flex flex-col gap-1 text-sm">
                Balance
                <input
                  type="number" name="credits" min={0} max={100000} defaultValue={tenant.credits}
                  className={dateClass}
                />
              </label>
              <label className="flex flex-col gap-1 text-sm">
                Monthly refill (blank = off, for demo accounts)
                <input
                  type="number" name="monthly_credits" min={1} max={100000}
                  defaultValue={tenant.monthly_credits ?? ""}
                  className={dateClass}
                />
              </label>
              <Button type="submit" size="sm">Save credits</Button>
            </form>
          </CardContent>
        </Card>
      )}

      {/* ponytail: tarjeta "Pagos" ocultada por confusa (M9 registro manual sin Stripe).
          changePayment/updatePayment se quedan intactos para reactivarla si hace falta. */}

      <h2 className="mb-2 mt-8 flex items-center gap-2 font-display text-lg font-semibold text-foreground">
        <StoreIcon className="h-4 w-4 text-muted-foreground" /> Tiendas
      </h2>
      <div className="mb-2 overflow-x-auto rounded-lg border">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Nombre</TableHead>
              <TableHead>Ubicación</TableHead>
              <TableHead>Idioma</TableHead>
              {/* El QR token solo existe para que el asistente resuelva la
                  tienda por link/cartel — un tenant de quoting nunca lo usa. */}
              {hasAssistant && <TableHead>QR token</TableHead>}
            </TableRow>
          </TableHeader>
          <TableBody>
            {stores.map((s) => (
              <TableRow key={s.id}>
                <TableCell>
                  {s.name}
                  {s.kind === "online" && <Badge variant="secondary" className="ml-2">En línea</Badge>}
                </TableCell>
                <TableCell>{s.location ?? "—"}</TableCell>
                <TableCell>{s.language}</TableCell>
                {hasAssistant && <TableCell className="font-mono text-xs">{s.qr_token}</TableCell>}
              </TableRow>
            ))}
            {stores.length === 0 && (
              <TableRow>
                <TableCell colSpan={hasAssistant ? 4 : 3} className="text-muted-foreground">
                  Sin tiendas.
                </TableCell>
              </TableRow>
            )}
          </TableBody>
        </Table>
      </div>

      {/* M9 (post-M10): links a las pantallas REALES — mismo tratamiento que ya
          tenía Analítica desde M9 original, ahora igual para Catálogo y Marca.
          Edición real ahí, no un resumen recortado en esta página. */}
      <p className="mb-6 flex flex-wrap gap-4 text-sm">
        {/* Catálogo y Marca sirven a los DOS productos (el catálogo alimenta a
            quoting igual que al asistente; Marca ahora incluye el store profile
            de Q0b). QRs y Analítica son solo del asistente. */}
        <Link href={`/superadmin/${tid}/catalogo`} className="inline-flex items-center gap-1.5 text-primary hover:underline">
          <Package className="h-3.5 w-3.5" /> Catálogo →
        </Link>
        <Link href={`/superadmin/${tid}/marca`} className="inline-flex items-center gap-1.5 text-primary hover:underline">
          <Palette className="h-3.5 w-3.5" /> Marca →
        </Link>
        {/* Rediseño 2026-10: lo que antes iba debajo de Marca, repartido como en el panel del admin. */}
        <Link href={`/superadmin/${tid}/tiendas`} className="inline-flex items-center gap-1.5 text-primary hover:underline">
          <StoreIcon className="h-3.5 w-3.5" /> Tiendas y en línea →
        </Link>
        <Link href={`/superadmin/${tid}/pagos`} className="inline-flex items-center gap-1.5 text-primary hover:underline">
          <CreditCard className="h-3.5 w-3.5" /> Pagos y facturas →
        </Link>
        {/* M14 — activar/apagar, límite y configuración del asistente en línea. */}
        <Link href={`/superadmin/${tid}/en-linea`} className="inline-flex items-center gap-1.5 text-primary hover:underline">
          <Globe className="h-3.5 w-3.5" /> En línea →
        </Link>
        {hasAssistant && (
          <Link href={`/superadmin/qr?tenant=${tenant.slug}`} className="inline-flex items-center gap-1.5 text-primary hover:underline">
            <QrCode className="h-3.5 w-3.5" /> QRs de esta cadena →
          </Link>
        )}
        {(hasAssistant || tenant.online_enabled) && (
          <Link href={`/superadmin/${tid}/analitica`} className="inline-flex items-center gap-1.5 text-primary hover:underline">
            <BarChart3 className="h-3.5 w-3.5" /> Analítica →
          </Link>
        )}
      </p>

      <Card className="mb-8">
        <CardHeader className="pb-3">
          <CardTitle className="text-base">Nueva tienda</CardTitle>
        </CardHeader>
        <CardContent>
          <form action={addStore} className="grid max-w-md gap-2.5">
            <Input name="name" placeholder="Nombre (Sucursal Centro)" required />
            <Input name="location" placeholder="Ubicación" />
            <select
              name="language"
              defaultValue="Spanish (México)"
              className="flex h-9 w-full rounded-md border border-input bg-transparent px-3 py-1 text-base shadow-sm transition-colors focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring md:text-sm"
            >
              <option value="Spanish (México)">Spanish (México)</option>
              <option value="English (United States)">English (United States)</option>
            </select>
            {/* El mapa de pasillos solo lo usa el asistente en tienda — para
                quoting no significa nada (ver agent.build_system_store). */}
            {hasAssistant && <Textarea name="store_map" placeholder="Mapa de pasillos" rows={6} />}
            <Button type="submit" className="justify-self-start">Crear tienda</Button>
          </form>
        </CardContent>
      </Card>

      <h2 className="mb-2 flex items-center gap-2 font-display text-lg font-semibold text-foreground">
        <Users className="h-4 w-4 text-muted-foreground" /> Usuarios
      </h2>
      <div className="mb-6 overflow-x-auto rounded-lg border">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Email</TableHead>
              <TableHead>Rol</TableHead>
              <TableHead>Tiendas</TableHead>
              <TableHead>Auth0</TableHead>
              <TableHead />
            </TableRow>
          </TableHeader>
          <TableBody>
            {tenant.users.map((u) => (
              <Fragment key={u.email}>
                <TableRow>
                  <TableCell>{u.email}</TableCell>
                  <TableCell>{u.role}</TableCell>
                  <TableCell>
                    {u.all_stores ? (
                      <Badge variant="secondary">Todas las tiendas</Badge>
                    ) : u.store_names.length ? (
                      u.store_names.join(", ")
                    ) : (
                      "—"
                    )}
                  </TableCell>
                  <TableCell>{u.auth0_sub ? "enlazado" : "pendiente"}</TableCell>
                  <TableCell>
                    <div className="flex justify-end gap-2">
                      <Button asChild variant="outline" size="sm">
                        <Link
                          href={editing === u.email ? `/superadmin/${tid}` : `/superadmin/${tid}?edit=${encodeURIComponent(u.email)}`}
                          scroll={false}
                        >
                          {editing === u.email ? "Cancelar" : "Editar"}
                        </Link>
                      </Button>
                      <form action={deleteUser.bind(null, tid, u.email)}>
                        <Button type="submit" variant="outline" size="sm">Borrar</Button>
                      </form>
                    </div>
                  </TableCell>
                </TableRow>
                {editing === u.email && (
                  <TableRow className="bg-muted/40 hover:bg-muted/40">
                    <TableCell colSpan={5}>
                      <form action={updateUserStores.bind(null, tid, u.email)} className="grid max-w-md gap-2.5 py-1">
                        {searchParams.edit_error && (
                          <p className="text-sm text-destructive">{searchParams.edit_error}</p>
                        )}
                        <fieldset className="grid gap-1.5 rounded-md border border-input bg-background px-3 py-2 text-sm">
                          <legend className="px-1 text-xs text-muted-foreground">Tiendas a las que ve</legend>
                          <StoreChecks stores={stores} checked={u} />
                        </fieldset>
                        <Button type="submit" size="sm" className="justify-self-start">Guardar</Button>
                      </form>
                    </TableCell>
                  </TableRow>
                )}
              </Fragment>
            ))}
            {tenant.users.length === 0 && (
              <TableRow>
                <TableCell colSpan={5} className="text-muted-foreground">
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
          {searchParams.error && (
            <Alert variant="destructive" className="mb-3 max-w-md">
              <AlertDescription>{searchParams.error}</AlertDescription>
              <ClearErrorParam />
            </Alert>
          )}
          <form action={addUser} className="grid max-w-md gap-2.5">
            <Input name="email" type="email" placeholder="email@cliente.com" required />
            <select name="role" defaultValue="admin" className={selectClass}>
              <option value="admin">Admin</option>
              <option value="user">Empleado (solo órdenes)</option>
            </select>
            {/* De aquí sale el idioma del correo de invitación (locale del
                usuario en Auth0) — ver admin_routes.create_user. */}
            <fieldset className="grid gap-1.5 rounded-md border border-input px-3 py-2 text-sm">
              <legend className="px-1 text-xs text-muted-foreground">Tiendas a las que ve</legend>
              <StoreChecks stores={stores} />
            </fieldset>
            <Button type="submit" className="justify-self-start">Pre-autorizar</Button>
          </form>
        </CardContent>
      </Card>
    </div>
  );
}
