import { apiGet } from "@/lib/api";
import { faltaOperador } from "@/components/orders-actions";
import { OnlineOrders } from "@/components/online-orders";

export const dynamic = "force-dynamic";

type Me = { email: string; operadores?: string[] };

// M14 — el empleado también prepara y envía los pedidos en línea.
export default async function PedidosEnLineaEmpleado() {
  let email = "";
  let sinOperador = false;
  try {
    const me = await apiGet<Me>("/api/me");
    email = me.email;
    sinOperador = await faltaOperador(me.operadores);
  } catch {
    // ver app/ordenes/page.tsx
  }
  return (
    <div className="mx-auto max-w-7xl px-6 py-8 sm:px-8">
      <h1 className="mb-6 font-display text-2xl font-semibold tracking-tight text-foreground">Pedidos en línea</h1>
      <OnlineOrders me={email} isAdmin={false} sinOperador={sinOperador} />
    </div>
  );
}
