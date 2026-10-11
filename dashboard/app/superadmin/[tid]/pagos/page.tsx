import { apiGet } from "@/lib/api";
import { RdHeader, RdPage } from "@/components/rd";
import { RdBack } from "@/components/rd-back";
import { PagosView } from "@/app/admin/pagos/view";

export const dynamic = "force-dynamic";

// Rediseño 2026-10: «Pagos y facturas» del tenant elegido (antes al final de su Marca).
export default async function TenantPagos({ params }: { params: { tid: string } }) {
  const { tid } = params;
  const tenant = await apiGet<{ name: string }>(`/api/admin/tenants/${tid}`).catch(() => null);

  return (
    <RdPage>
      <RdHeader
        back={<RdBack href={`/superadmin/${tid}`}>{tenant?.name ?? "Tenant"}</RdBack>}
        title={`Pagos y facturas${tenant ? ` — ${tenant.name}` : ""}`}
        desc="Cómo le pagan sus clientes y si pueden pedir factura desde el chat."
      />
      <PagosView tenantId={tid} />
    </RdPage>
  );
}
