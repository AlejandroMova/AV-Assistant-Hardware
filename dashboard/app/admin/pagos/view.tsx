import { apiGet } from "@/lib/api";
import { RdError, RdSection } from "@/components/rd";
import { detalle, type BrandingResponse } from "@/components/tenant-settings";
import { InvoiceToggle } from "@/app/admin/marca/invoice-toggle";
import { NetPayForm, StorePaymentRow } from "@/app/admin/marca/netpay-form";

// Rediseño 2026-10 — «Pagos y facturas»: solo reubica lo que antes estaba al final de Marca
// (cuenta NetPay, pago con tarjeta por sucursal y en línea, factura). Mismos endpoints
// (/api/branding/...). La reusa /superadmin/[tid]/pagos con `tenantId`.
export async function PagosView({ tenantId }: { tenantId?: string }) {
  let branding: BrandingResponse | null = null;
  let error = "";
  try {
    branding = await apiGet<BrandingResponse>(`/api/branding${tenantId ? `?tenant_id=${tenantId}` : ""}`);
  } catch (e) {
    error = detalle(e);
  }
  if (!branding) return <RdError>{error}</RdError>;

  return (
    <div className="flex flex-col gap-5">
      <RdSection n={1} title="Cuenta NetPay" desc="Conecta tu cuenta para cobrar con tarjeta. Va primero porque los pagos dependen de ella.">
        <NetPayForm initialHint={branding.netpay_key_hint} tenantId={tenantId} />
      </RdSection>
      <RdSection n={2} title="Pago con tarjeta" desc="Dónde aparece el botón «Pagar con tarjeta».">
        <div className="flex flex-col">
          {branding.stores.map((s) => (
            <StorePaymentRow key={s.id} store={s} options={branding!.payment_providers} tenantId={tenantId} />
          ))}
          {!branding.netpay_key_hint && (
            <p className="m-0 pt-3 text-[13px] text-rd-sub">Conecta tu cuenta NetPay arriba para que aparezca el botón «Pagar con tarjeta».</p>
          )}
        </div>
      </RdSection>
      <RdSection n={3} title="Facturas" desc="En todas tus tiendas y en el chat en línea.">
        <InvoiceToggle initial={branding.invoice_enabled} tenantId={tenantId} />
      </RdSection>
    </div>
  );
}
