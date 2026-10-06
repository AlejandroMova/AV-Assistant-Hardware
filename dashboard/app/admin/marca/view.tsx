import { apiGet } from "@/lib/api";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { StoreProfileForm } from "@/components/store-profile-form";
import { AssistantSettingsForm } from "@/components/assistant-settings-form";
import type { StoreProfile } from "@/components/store-profile-actions";
import { BrandingForm } from "./branding-form";
import { NetPayForm, PaymentProviderSelect } from "./netpay-form";
import type { Branding } from "./actions";

// M5, extraído para M9 (post-M10): mismo patrón que AnalyticsView (M7) —
// fetch + presentación en un solo componente reusado por /admin/marca y
// /superadmin/[tid]/marca. `tenantId` ausente = "el tenant del usuario
// logueado" (admin normal); presente = el tenant que eligió el superadmin.
// El backend (branding_routes._resolve_tenant) valida los dos casos.
// netpay_key_hint: últimos 4 de la llave de NetPay del tenant (null = sin pago con
// tarjeta); va aparte de Branding porque no es parte de los colores que edita BrandingForm.
type BrandingResponse = Branding & {
  stores: { id: string; name: string; qr_token: string }[];
  netpay_key_hint: string | null;
  payment_provider: string; // M14 — pagos.py
  payment_providers: { id: string; name: string }[];
};

export async function MarcaView({
  tenantId,
  stores,
}: {
  tenantId?: string;
  // Q0b: el store profile (description + store_map) no vive en /api/branding.
  // /superadmin/[tid]/marca ya trae su propia lista de tiendas (GET
  // /api/admin/tenants/{tid}/stores) y la pasa aquí para no duplicar el fetch;
  // /admin/marca no la pasa, así que este componente la trae de GET /api/stores.
  stores?: StoreProfile[];
}) {
  let branding: BrandingResponse | null = null;
  let profileStores: StoreProfile[] = stores ?? [];
  let error = "";
  try {
    const qs = tenantId ? `?tenant_id=${tenantId}` : "";
    branding = await apiGet<BrandingResponse>(`/api/branding${qs}`);
    if (!stores) profileStores = await apiGet<StoreProfile[]>("/api/stores");
  } catch (e) {
    error = String(e);
  }

  const marcaPath = tenantId ? `/superadmin/${tenantId}/marca` : "/admin/marca";

  return (
    <>
      {error && (
        <Alert variant="destructive" className="mb-6">
          <AlertDescription className="font-mono text-xs">{error}</AlertDescription>
        </Alert>
      )}
      {branding && (
        <BrandingForm initial={branding} qrToken={branding.stores[0]?.qr_token ?? null} tenantId={tenantId} />
      )}

      {/* El en línea (M14) edita nombre, descripción y zona en su propia configuración. */}
      {profileStores.some((s) => s.kind !== "online") && (
        <div className="mt-8 flex flex-col gap-5">
          <h2 className="font-display text-lg font-semibold text-foreground">Perfil de la tienda</h2>
          {profileStores.filter((s) => s.kind !== "online").map((s) => (
            <StoreProfileForm key={s.id} store={s} paths={[marcaPath]} />
          ))}
        </div>
      )}

      {/* Pagar con link: una cuenta NetPay por tenant, para todas sus sucursales.
          La editan el admin y el superadmin. */}
      {branding && (
        <div className="mt-8 flex flex-col gap-5">
          <h2 className="font-display text-lg font-semibold text-foreground">Pagos con tarjeta</h2>
          <PaymentProviderSelect value={branding.payment_provider} options={branding.payment_providers} tenantId={tenantId} />
          {branding.payment_provider === "netpay" && (
            <NetPayForm initialHint={branding.netpay_key_hint} tenantId={tenantId} />
          )}
        </div>
      )}

      {/* Solo superadmin: tenantId presente = /superadmin/[tid]/marca, y ahí las
          tiendas vienen de /api/admin/... con special_request/welcome_subtitle. */}
      {tenantId && profileStores.length > 0 && (
        <div className="mt-8 flex flex-col gap-5">
          <h2 className="font-display text-lg font-semibold text-foreground">Ajustes del asistente</h2>
          {profileStores.map((s) => (
            <AssistantSettingsForm key={s.id} store={s} paths={[marcaPath]} />
          ))}
        </div>
      )}
    </>
  );
}
