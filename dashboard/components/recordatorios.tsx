"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { listReminders, type Reminder } from "./orders-actions";

// Prototipo Américas: franja arriba de todas las pantallas del panel mientras haya pedidos sin
// confirmar a los que ya les toca seguimiento. La regla vive en el backend (orders_routes._RECORDAR).
export function Recordatorios({ href }: { href: string }) {
  const [lista, setLista] = useState<Reminder[]>([]);

  useEffect(() => {
    // Si la consulta falla se deja lo último que se vio: es un aviso, no debe tirar la pantalla.
    const consultar = () => listReminders().then(setLista).catch(() => {});
    consultar();
    // ponytail: consulta cada 30 s, como el tablero. Un aviso de media hora no necesita tiempo real.
    const id = setInterval(consultar, 30000);
    // Al usar un botón de la orden (confirmacion.tsx) se actualiza de inmediato.
    window.addEventListener("orden-atendida", consultar);
    return () => {
      clearInterval(id);
      window.removeEventListener("orden-atendida", consultar);
    };
  }, []);

  if (lista.length === 0) return null;
  return (
    <Link
      href={href}
      role="status"
      className="sticky top-0 z-20 flex flex-wrap items-center justify-between gap-x-4 gap-y-1 bg-rd-orange px-5 py-3 text-sm font-semibold text-white hover:bg-rd-orange/90"
    >
      <span>
        {lista.length === 1 ? "1 orden sin confirmar" : `${lista.length} órdenes sin confirmar`}:{" "}
        <span className="font-normal">{lista.map((r) => `#${r.number}${r.nombre ? ` ${r.nombre}` : ""}`).join(", ")}</span>
      </span>
      <span className="underline">Ver órdenes</span>
    </Link>
  );
}
