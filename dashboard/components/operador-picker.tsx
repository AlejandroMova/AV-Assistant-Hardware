"use client";

import { useState, useTransition, type FormEvent } from "react";
import { UserRound } from "lucide-react";
import { cn } from "@/lib/utils";
import { agregarOperador, elegirOperador } from "./orders-actions";

// Quién está usando la cuenta, justo arriba del correo en el sidebar (tiendas con un solo
// correo para varias personas). Opcional: "Tomar" funciona sin nombre, pero mientras el
// correo tenga nombres y ninguno esté elegido se pinta en rojo para que lo vean. Sin
// nombres guardados, solo un "+ Agregar nombre" discreto (cuentas de una sola persona).
// Renombrar/borrar es del admin, en Equipo.
const AGREGAR = "__agregar__";

export function OperadorPicker({ operadores, actual }: { operadores: string[]; actual: string }) {
  const [agregando, setAgregando] = useState(false);
  const [nuevo, setNuevo] = useState("");
  const [error, setError] = useState("");
  const [pending, startTransition] = useTransition();
  const sinElegir = operadores.length > 0 && !actual;

  function elegir(valor: string) {
    if (valor === AGREGAR) return setAgregando(true);
    startTransition(() => elegirOperador(valor));
  }

  function agregar(e: FormEvent) {
    e.preventDefault();
    setError("");
    startTransition(async () => {
      const r = await agregarOperador(nuevo);
      if (!r.ok) return setError(r.message);
      setAgregando(false);
      setNuevo("");
    });
  }

  if (agregando) {
    return (
      <form onSubmit={agregar} className="mx-2 mb-2 space-y-1.5 rounded-lg bg-navy-700 px-3 py-2">
        <input
          autoFocus
          value={nuevo}
          onChange={(e) => setNuevo(e.target.value)}
          maxLength={60}
          required
          placeholder="Tu nombre"
          aria-label="Nombre nuevo"
          className="w-full rounded-md border border-navy-600 bg-navy-900 px-2 py-1.5 text-xs text-white placeholder:text-[#B7BFD4]"
        />
        {error && <p className="text-[11px] text-red-300">{error}</p>}
        <div className="flex gap-1.5">
          <button type="submit" disabled={pending} className="rounded-md bg-accent-600 px-2.5 py-1 text-xs font-semibold text-white disabled:opacity-60">
            Guardar
          </button>
          <button type="button" onClick={() => setAgregando(false)} className="rounded-md px-2.5 py-1 text-xs text-[#B7BFD4] hover:text-white">
            Cancelar
          </button>
        </div>
      </form>
    );
  }

  if (operadores.length === 0) {
    return (
      <button
        type="button"
        onClick={() => setAgregando(true)}
        className="mx-2 mb-2 flex items-center gap-2 rounded-lg px-3 py-1.5 text-xs text-[#B7BFD4] hover:bg-navy-700 hover:text-white"
      >
        <UserRound className="h-3.5 w-3.5" /> + Agregar nombre
      </button>
    );
  }

  return (
    <label
      className={cn(
        "mx-2 mb-2 flex flex-col gap-1 rounded-lg px-3 py-2",
        sinElegir ? "bg-destructive/25 ring-1 ring-destructive" : "bg-navy-700",
      )}
    >
      <span className={cn("font-mono text-[10px] font-semibold uppercase tracking-wider", sinElegir ? "text-red-200" : "text-accent-400")}>
        {sinElegir ? "¿Quién está usando la cuenta?" : "Usando la cuenta"}
      </span>
      <select
        value={actual}
        disabled={pending}
        onChange={(e) => elegir(e.target.value)}
        className={cn(
          "w-full rounded-md border bg-navy-900 px-2 py-1.5 text-xs font-semibold text-white",
          sinElegir ? "border-destructive" : "border-navy-600",
        )}
      >
        <option value="" disabled>
          Elige tu nombre
        </option>
        {operadores.map((n) => (
          <option key={n} value={n}>
            {n}
          </option>
        ))}
        <option value={AGREGAR}>+ Agregar nombre…</option>
      </select>
    </label>
  );
}
