import { Globe } from "lucide-react";
import { apiGet } from "@/lib/api";
import { faltaOperador } from "@/components/orders-actions";
import { OnlineOrders } from "@/components/online-orders";

export const dynamic = "force-dynamic";

type Me = { email: string; operadores?: string[] };

// M14 — Pedidos del asistente en línea (envíos y para recoger).
export default async function PedidosEnLineaPage() {
  let email = "";
  let sinOperador = false;
  try {
    const me = await apiGet<Me>("/api/me");
    email = me.email;
    sinOperador = await faltaOperador(me.operadores);
  } catch {
    // Sin email, "Marcar enviado" solo aparece en lo que nadie tomó; el resto sigue visible.
  }
  return (
    <div className="mx-auto max-w-7xl px-6 py-8 sm:px-8">
      <div className="mb-6 flex items-center gap-3">
        <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-primary/10 text-primary">
          <Globe className="h-5 w-5" />
        </div>
        <h1 className="font-display text-2xl font-semibold tracking-tight text-foreground">Pedidos en línea</h1>
      </div>
      <OnlineOrders me={email} isAdmin sinOperador={sinOperador} />
    </div>
  );
}
