import Link from "next/link";
import { ArrowLeft, Palette } from "lucide-react";
import { apiGet } from "@/lib/api";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { MarcaView } from "@/app/admin/marca/view";
import type { StoreProfile } from "@/components/store-profile-actions";

export const dynamic = "force-dynamic";

// M9 (post-M10): pantalla REAL de marca, no el resumen de swatches de antes —
// reusa MarcaView (M5) tal cual, mismo patrón que /superadmin/[tid]/analitica.
// tenantId={tid} hace que MarcaView pida /api/branding?tenant_id={tid} y que
// updateBranding/uploadLogo manden ese mismo query param — edición real sobre
// el tenant elegido, validada en el backend (branding_routes._resolve_tenant).
type Tenant = { id: string; name: string };

export default async function TenantMarca({ params }: { params: { tid: string } }) {
  const { tid } = params;
  let tenant: Tenant | null = null;
  let stores: StoreProfile[] = [];
  let error = "";
  try {
    [tenant, stores] = await Promise.all([
      apiGet<Tenant>(`/api/admin/tenants/${tid}`),
      apiGet<StoreProfile[]>(`/api/admin/tenants/${tid}/stores`),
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
          <Palette className="h-5 w-5" />
        </div>
        <h1 className="font-display text-2xl font-semibold tracking-tight text-foreground">
          Marca{tenant ? ` — ${tenant.name}` : ""}
        </h1>
      </div>
      {error && (
        <Alert variant="destructive" className="mb-6">
          <AlertDescription className="font-mono text-xs">{error}</AlertDescription>
        </Alert>
      )}
      {!error && <MarcaView tenantId={tid} stores={stores} />}
    </div>
  );
}
