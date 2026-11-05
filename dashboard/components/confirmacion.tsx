"use client";

import { useState, useTransition } from "react";
import { rdBtnSecondary, rdInput } from "./rd";
import { cancelOrder, followUp, takeOrder, type Order } from "./orders-actions";

// Prototipo Américas: lo que hace el vendedor con un pedido que confirma por teléfono
// (payment='acordar'). Lo comparten el tablero de Órdenes y Pedidos en línea. En estos pedidos,
// confirmar es tomar la orden (status 'taken').
const MOTIVOS = ["Por el precio", "No había existencia", "Ya no lo necesita", "No se le localizó", "Otro"];

export function Confirmacion({
  order,
  sinOperador,
  onChanged,
}: {
  order: Pick<Order, "id" | "status" | "followup_at" | "followup_by">;
  sinOperador: boolean;
  onChanged: () => void;
}) {
  const [pending, startTransition] = useTransition();
  const [error, setError] = useState("");
  const [cancelando, setCancelando] = useState(false);
  const [motivo, setMotivo] = useState("");

  function run(action: () => Promise<{ ok: boolean; message?: string }>) {
    setError("");
    startTransition(async () => {
      const r = await action();
      if (r.ok) {
        onChanged();
        window.dispatchEvent(new Event("orden-atendida")); // la franja de recordatorios
      } else setError(r.message ?? "No se pudo actualizar la orden");
    });
  }

  const apagado = pending || sinOperador;
  return (
    <div className="flex flex-col gap-2">
      {order.followup_at && order.status === "pending" && (
        <p className="m-0 text-[13px] text-rd-sub">
          Último seguimiento: {order.followup_by},{" "}
          {new Date(order.followup_at).toLocaleTimeString("es-MX", { hour: "2-digit", minute: "2-digit" })}
        </p>
      )}
      {error && <p className="m-0 text-[13px] text-destructive">{error}</p>}
      {sinOperador && <p className="m-0 text-[13px] text-rd-warntx">Elige tu nombre abajo a la izquierda para atender esta orden.</p>}

      {order.status === "pending" && (
        <>
          <button
            type="button"
            disabled={apagado}
            onClick={() => run(() => takeOrder(order.id))}
            className="h-[46px] w-full rounded-[10px] bg-rd-navy text-[15px] font-semibold text-white hover:bg-rd-navyh disabled:opacity-60"
          >
            Confirmar orden
          </button>
          <button type="button" disabled={apagado} onClick={() => run(() => followUp(order.id))} className={rdBtnSecondary}>
            Ya llamé, sigue sin confirmar
          </button>
        </>
      )}

      {cancelando ? (
        <div className="flex flex-col gap-2 rounded-[12px] bg-rd-bg p-3">
          <label className="flex flex-col gap-1 text-[13px] font-semibold">
            ¿Por qué canceló?
            <select value={motivo} onChange={(e) => setMotivo(e.target.value)} className={rdInput}>
              <option value="">Elige un motivo</option>
              {MOTIVOS.map((m) => (
                <option key={m} value={m}>{m}</option>
              ))}
            </select>
          </label>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              disabled={apagado || !motivo}
              onClick={() => run(() => cancelOrder(order.id, motivo))}
              className="min-h-[40px] flex-1 rounded-[10px] bg-destructive px-3 text-sm font-semibold text-white hover:bg-destructive/90 disabled:opacity-60"
            >
              Cancelar orden
            </button>
            <button type="button" disabled={pending} onClick={() => setCancelando(false)} className={rdBtnSecondary}>
              Volver
            </button>
          </div>
        </div>
      ) : (
        <button
          type="button"
          disabled={apagado}
          onClick={() => setCancelando(true)}
          className="min-h-[40px] w-full rounded-[10px] text-sm font-semibold text-destructive hover:bg-destructive/5 disabled:opacity-60"
        >
          El cliente canceló
        </button>
      )}
    </div>
  );
}
