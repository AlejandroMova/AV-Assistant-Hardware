import { apiGet } from "@/lib/api";
import { OnlineOrders } from "@/components/online-orders";

export const dynamic = "force-dynamic";

type Me = { email: string };

// M14 — el empleado también prepara y envía los pedidos en línea.
export default async function PedidosEnLineaEmpleado() {
  let email = "";
  try {
    email = (await apiGet<Me>("/api/me")).email;
  } catch {
    // ver app/ordenes/page.tsx
  }
  return (
    <div className="mx-auto max-w-7xl px-6 py-8 sm:px-8">
      <h1 className="mb-6 font-display text-2xl font-semibold tracking-tight text-foreground">Pedidos en línea</h1>
      <OnlineOrders me={email} isAdmin={false} />
    </div>
  );
}
