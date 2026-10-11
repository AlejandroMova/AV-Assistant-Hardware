import { apiGet } from "@/lib/api";
import { faltaOperador } from "@/components/orders-actions";
import { OrdersBoard } from "@/components/orders-board";
import { RdPage } from "@/components/rd";

export const dynamic = "force-dynamic";

type Me = { email: string; operadores?: string[] };

export default async function OrdenesPage() {
  let email = "";
  let sinOperador = false;
  try {
    const me = await apiGet<Me>("/api/me");
    email = me.email;
    sinOperador = await faltaOperador(me.operadores);
  } catch {
    // Sin email no se puede saber "lo que yo tomé" — el botón Completar solo
    // no aparecerá hasta que /api/me responda; el tablero sigue visible.
  }

  return (
    <RdPage wide>
      <OrdersBoard me={email} isAdmin={false} sinOperador={sinOperador} />
    </RdPage>
  );
}
