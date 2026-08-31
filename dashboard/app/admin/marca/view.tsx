import { apiGet } from "@/lib/api";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { BrandingForm } from "./branding-form";
import type { Branding } from "./actions";

// M5, extraído para M9 (post-M10): mismo patrón que AnalyticsView (M7) —
// fetch + presentación en un solo componente reusado por /admin/marca y
// /superadmin/[tid]/marca. `tenantId` ausente = "el tenant del usuario
// logueado" (admin normal); presente = el tenant que eligió el superadmin.
// El backend (branding_routes._resolve_tenant) valida los dos casos.
type BrandingResponse = Branding & { stores: { id: string; name: string; qr_token: string }[] };

export async function MarcaView({ tenantId }: { tenantId?: string }) {
  let data: BrandingResponse | null = null;
  let error = "";
  try {
    const qs = tenantId ? `?tenant_id=${tenantId}` : "";
    data = await apiGet<BrandingResponse>(`/api/branding${qs}`);
  } catch (e) {
    error = String(e);
  }

  return (
    <>
      {error && (
        <Alert variant="destructive" className="mb-6">
          <AlertDescription className="font-mono text-xs">{error}</AlertDescription>
        </Alert>
      )}
      {data && (
        <BrandingForm initial={data} qrToken={data.stores[0]?.qr_token ?? null} tenantId={tenantId} />
      )}
    </>
  );
}
