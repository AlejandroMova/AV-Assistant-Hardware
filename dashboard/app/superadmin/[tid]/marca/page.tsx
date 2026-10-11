import { apiGet } from "@/lib/api";
import { RdError, RdHeader, RdPage } from "@/components/rd";
import { RdBack } from "@/components/rd-back";
import { MarcaView } from "@/app/admin/marca/view";
import type { StoreProfile } from "@/components/store-profile-actions";

export const dynamic = "force-dynamic";

// M9 + rediseño 2026-10: la misma Marca que ve el admin, sobre el tenant elegido. tenantId={tid}
// hace que cada acción mande ?tenant_id={tid} (el backend lo valida, branding_routes._resolve_tenant).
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
    <RdPage wide>
      <RdHeader
        back={<RdBack href={`/superadmin/${tid}`}>{tenant?.name ?? "Tenant"}</RdBack>}
        title={`Marca${tenant ? ` — ${tenant.name}` : ""}`}
        desc="Cómo se ve el asistente de este tenant y cómo se presenta ante sus clientes."
      />
      {error ? <RdError>{error}</RdError> : <MarcaView tenantId={tid} stores={stores} />}
    </RdPage>
  );
}
