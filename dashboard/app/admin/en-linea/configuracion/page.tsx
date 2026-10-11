import { RdHeader, RdPage } from "@/components/rd";
import { TiendasDesc, TiendasView } from "./view";

export const dynamic = "force-dynamic";

// M14 + rediseño 2026-10: «Tiendas y en línea». Misma ruta que la antigua «Configurar en línea»;
// ahora también trae cada sucursal (zona horaria, mapa de pasillos, pedidos desde el chat).
export default function TiendasPage() {
  return (
    <RdPage>
      <RdHeader title="Tiendas y en línea" desc={<TiendasDesc marcaHref="/admin/marca" />} />
      <TiendasView />
    </RdPage>
  );
}
