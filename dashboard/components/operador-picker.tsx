"use client";

import { useState, useTransition, type FormEvent } from "react";
import { cn } from "@/lib/utils";
import { agregarOperador, elegirOperador } from "./orders-actions";

// Quién está usando la cuenta, abajo del correo en la barra lateral (tiendas con un solo correo
// para varias personas). Rediseño 2026-10: un botón punteado «+ Agregar mi nombre» abre en el
// mismo lugar un editor (Tu nombre, Guardar, Cancelar). Con nombres guardados queda además el
// selector de quién la usa; mientras ninguno esté elegido se pinta en rojo, porque «Tomar» no
// funciona sin nombre en ese caso. Renombrar/borrar es del admin, en Equipo.
export function OperadorPicker({ operadores, actual }: { operadores: string[]; actual: string }) {
  const [agregando, setAgregando] = useState(false);
  const [nuevo, setNuevo] = useState("");
  const [error, setError] = useState("");
  const [pending, startTransition] = useTransition();
  const sinElegir = operadores.length > 0 && !actual;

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
      <form onSubmit={agregar} className="flex flex-col gap-2 rounded-[10px] bg-white/[.08] p-3">
        <label htmlFor="operador-nuevo" className="text-xs font-semibold text-white">
          Tu nombre
        </label>
        <input
          id="operador-nuevo"
          autoFocus
          value={nuevo}
          onChange={(e) => setNuevo(e.target.value)}
          maxLength={60}
          required
          placeholder="Ej. Ana Ortiz"
          className="h-11 w-full rounded-lg border border-white/25 bg-white px-2.5 text-sm text-rd-ink focus:outline-none focus:ring-[3px] focus:ring-rd-green/40"
        />
        <span className="text-xs leading-[1.4] text-rd-lav2">Así te ve tu equipo en Órdenes y Equipo.</span>
        {error && <p className="m-0 text-xs text-red-300">{error}</p>}
        <div className="flex gap-2">
          <button type="submit" disabled={pending} className="h-11 flex-1 rounded-lg bg-rd-green text-[13px] font-semibold text-white disabled:opacity-60">
            Guardar
          </button>
          <button
            type="button"
            onClick={() => {
              setAgregando(false);
              setError("");
            }}
            className="h-11 flex-1 rounded-lg border border-white/25 text-[13px] font-semibold text-white"
          >
            Cancelar
          </button>
        </div>
      </form>
    );
  }

  return (
    <>
      {operadores.length > 0 && (
        <label
          className={cn(
            "flex flex-col gap-1.5 rounded-[10px] p-2.5",
            sinElegir ? "bg-destructive/25 ring-1 ring-destructive" : "bg-white/[.08]",
          )}
        >
          <span className={cn("text-xs font-semibold", sinElegir ? "text-red-200" : "text-rd-lav2")}>
            {sinElegir ? "¿Quién está usando la cuenta?" : "Usando la cuenta"}
          </span>
          <select
            value={actual}
            disabled={pending}
            onChange={(e) => startTransition(() => elegirOperador(e.target.value))}
            className={cn(
              "h-11 w-full rounded-lg border bg-rd-navyh px-2.5 text-sm font-semibold text-white",
              sinElegir ? "border-destructive" : "border-white/25",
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
          </select>
        </label>
      )}
      <button
        type="button"
        onClick={() => setAgregando(true)}
        className="h-11 rounded-[9px] border border-dashed border-white/35 text-[13px] font-semibold text-white hover:bg-white/[.06]"
      >
        {operadores.length > 0 ? "+ Agregar otro nombre" : "+ Agregar mi nombre"}
      </button>
    </>
  );
}
