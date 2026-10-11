import { apiGet } from "@/lib/api";
import { RdError, RdHeader, RdPage } from "@/components/rd";
import { RdBack } from "@/components/rd-back";
import type { StoreProfile } from "@/components/store-profile-actions";
import { TiendasDesc, TiendasView } from "@/app/admin/en-linea/configuracion/view";

export const dynamic = "force-dynamic";

// Rediseño 2026-10: «Tiendas y en línea» del tenant elegido. Además de lo que ve el admin, cada
// sucursal trae las instrucciones especiales del asistente (antes «Ajustes del asistente» en Marca).
type Tenant = { id: string; name: string };

export default async function TenantTiendas({ params }: { params: { tid: string } }) {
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
    <RdPage>
      <RdHeader
        back={<RdBack href={`/superadmin/${tid}`}>{tenant?.name ?? "Tenant"}</RdBack>}
        title={`Tiendas y en línea${tenant ? ` — ${tenant.name}` : ""}`}
        desc={<TiendasDesc marcaHref={`/superadmin/${tid}/marca`} />}
      />
      {error ? <RdError>{error}</RdError> : <TiendasView tenantId={tid} stores={stores} />}
    </RdPage>
  );
}
