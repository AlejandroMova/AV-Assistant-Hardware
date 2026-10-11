import { RdHeader, RdPage } from "@/components/rd";
import { PagosView } from "./view";

export const dynamic = "force-dynamic";

export default function PagosPage() {
  return (
    <RdPage>
      <RdHeader title="Pagos y facturas" desc="Cómo te pagan tus clientes y si pueden pedir factura desde el chat." />
      <PagosView />
    </RdPage>
  );
}
