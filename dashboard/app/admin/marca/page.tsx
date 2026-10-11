import { RdHeader, RdPage } from "@/components/rd";
import { MarcaView } from "./view";

export const dynamic = "force-dynamic";

// M5 — nivel admin (por tenant). La vista en sí vive en ./view.tsx: la reusa /superadmin/[tid]/marca.
export default function MarcaPage() {
  return (
    <RdPage wide>
      <RdHeader
        title="Marca"
        desc="Cómo se ve tu asistente y cómo se presenta ante tus clientes. Los cambios se ven en la vista previa antes de guardar."
      />
      <MarcaView />
    </RdPage>
  );
}
