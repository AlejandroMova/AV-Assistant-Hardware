import Link from "next/link";
import { ArrowLeft, BarChart3 } from "lucide-react";
import { apiGet } from "@/lib/api";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { AnalyticsView } from "@/app/admin/analitica/view";

export const dynamic = "force-dynamic";

// M9: "ver el dashboard de cualquier tenant en modo lectura, reusando los
// componentes de M3/M4/M5/M7". AnalyticsView (M7) ya es de solo lectura —
// consulta y exporta CSV, nunca escribe — así que se reusa tal cual, solo con
// la lista de tiendas de ESTE tenant (GET /api/admin/tenants/{tid}/stores, M1)
// en vez de GET /api/stores (que trae las del usuario logueado).
type Tenant = { id: string; name: string; online_enabled: boolean };
type Store = { id: string; name: string; kind: "tienda" | "online" };

export default async function TenantAnalytics({ params }: { params: { tid: string } }) {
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

  return (
    <div className="mx-auto max-w-5xl px-6 py-8 sm:px-8">
      <Link href={`/superadmin/${tid}`} className="mb-4 inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground">
        <ArrowLeft className="h-3.5 w-3.5" /> {tenant?.name ?? "Tenant"}
      </Link>
      <div className="mb-6 flex items-center gap-3">
        <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-primary/10 text-primary">
          <BarChart3 className="h-5 w-5" />
        </div>
        <h1 className="font-display text-2xl font-semibold tracking-tight text-foreground">
          Analítica{tenant ? ` — ${tenant.name}` : ""}
        </h1>
      </div>
      {error && (
        <Alert variant="destructive" className="mb-6">
          <AlertDescription className="font-mono text-xs">{error}</AlertDescription>
        </Alert>
      )}
      {!error && (
        <AnalyticsView
          tenantId={tid}
          // El en línea apagado no se mide (su fila sigue existiendo, ver admin_routes.set_online).
          stores={stores
            .filter((s) => s.kind !== "online" || tenant?.online_enabled)
            .map((s) => ({ ...s, tenant: tenant?.name ?? "" }))}
        />
      )}
    </div>
  );
}
