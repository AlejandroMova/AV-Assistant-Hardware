import Link from "next/link";
import { ArrowLeft, Image as ImageIcon, Package } from "lucide-react";
import { apiGet } from "@/lib/api";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { CatalogoView, type CatalogStore } from "@/app/admin/catalogo/view";
import { FichasView } from "./fichas-view";
import { DocumentosTiendaView } from "./documentos-view";
import { listarDocumentos, type Documento } from "@/app/superadmin/documentos/actions";

export const dynamic = "force-dynamic";

// M9 (post-M10): pantalla REAL de catálogo, no un resumen — reusa CatalogoView
// (M3) tal cual, mismo patrón que /superadmin/[tid]/analitica reusando
// AnalyticsView. Igual que ahí, solo cambia de dónde sale la lista de tiendas:
// GET /api/admin/tenants/{tid}/stores (M1) en vez de GET /api/stores (que trae
// las del usuario logueado). Edición real: UploadForm llama los mismos
// endpoints (/api/stores/{id}/catalog), que ya validan "dueño o superadmin".
type Tenant = { id: string; name: string };
type Store = {
  id: string;
  name: string;
  location: string | null;
  catalog_source: "csv" | "api";
  catalog_updated_at: string | null;
  item_count: number;
};

export default async function TenantCatalogo({ params }: { params: { tid: string } }) {
  const { tid } = params;
  let tenant: Tenant | null = null;
  let stores: Store[] = [];
  let documentos: Documento[] = [];
  let error = "";
  try {
    [tenant, stores, documentos] = await Promise.all([
      apiGet<Tenant>(`/api/admin/tenants/${tid}`),
      apiGet<Store[]>(`/api/admin/tenants/${tid}/stores`),
      listarDocumentos(),
    ]);
  } catch (e) {
    error = String(e);
  }

  return (
    <div className="mx-auto max-w-3xl px-6 py-8 sm:px-8">
      <Link href={`/superadmin/${tid}`} className="mb-4 inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground">
        <ArrowLeft className="h-3.5 w-3.5" /> {tenant?.name ?? "Tenant"}
      </Link>
      <div className="mb-6 flex items-center gap-3">
        <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-primary/10 text-primary">
          <Package className="h-5 w-5" />
        </div>
        <h1 className="font-display text-2xl font-semibold tracking-tight text-foreground">
          Catálogo{tenant ? ` — ${tenant.name}` : ""}
        </h1>
        <Link href={`/superadmin/${tid}/catalogo/fotos`} className="ml-auto inline-flex items-center gap-1.5 text-sm text-primary hover:underline">
          <ImageIcon className="h-4 w-4" /> Fotos de productos
        </Link>
      </div>
      {error && (
        <Alert variant="destructive" className="mb-6">
          <AlertDescription className="font-mono text-xs">{error}</AlertDescription>
        </Alert>
      )}
      {!error && (
        <>
          <CatalogoView stores={stores.map((s) => ({ ...s, tenant: tenant?.name ?? "" }))} />
          <DocumentosTiendaView stores={stores} documentos={documentos} />
          <FichasView stores={stores} />
        </>
      )}
    </div>
  );
}
