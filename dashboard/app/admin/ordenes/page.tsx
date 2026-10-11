import { apiGet } from "@/lib/api";
import { RdError, RdPage, rdCard } from "@/components/rd";
import { OrdersBoard } from "@/components/orders-board";
import { faltaOperador, orderStats, type OrderStat } from "@/components/orders-actions";

export const dynamic = "force-dynamic";

type Me = { email: string; operadores?: string[] };

function iniciales(nombre: string): string {
  const base = nombre.includes("@") ? nombre.split("@")[0] : nombre;
  return base.trim().split(/\s+/).slice(0, 2).map((w) => w[0]).join("").toUpperCase() || "?";
}

export default async function AdminOrdenesPage() {
  let email = "";
  let sinOperador = false;
  let stats: OrderStat[] = [];
  let error = "";
  try {
    const me = await apiGet<Me>("/api/me");
    email = me.email;
    sinOperador = await faltaOperador(me.operadores);
    stats = await orderStats();
  } catch (e) {
    error = String(e);
  }

  return (
    <RdPage wide>
      <OrdersBoard me={email} isAdmin sinOperador={sinOperador} />

      <section className="flex flex-col gap-4 pt-4">
        <div className="flex flex-col gap-0.5">
          <h2 className="m-0 text-xl font-bold">Por empleado</h2>
          <p className="m-0 text-sm text-rd-sub">Quién tomó cada orden y cuántas completó.</p>
        </div>
        {error && <RdError>{error}</RdError>}
        {!error && (
          <div className={rdCard}>
            {stats.length === 0 ? (
              <p className="m-0 px-6 py-8 text-center text-sm text-rd-sub">Nadie ha tomado una orden todavía.</p>
            ) : (
              stats.map((s) => (
                <div key={s.taken_by} className="flex items-center gap-3 border-b border-rd-div px-6 py-4 last:border-b-0">
                  <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-rd-note text-[13px] font-bold text-rd-navy">
                    {iniciales(s.taken_by)}
                  </span>
                  <span className="min-w-0 flex-1 truncate text-[15px] font-semibold">{s.taken_by}</span>
                  <span className="shrink-0 text-sm text-rd-sub">
                    {s.taken} tomada{s.taken === 1 ? "" : "s"} · {s.completed} completada{s.completed === 1 ? "" : "s"}
                  </span>
                </div>
              ))
            )}
          </div>
        )}
      </section>
    </RdPage>
  );
}
