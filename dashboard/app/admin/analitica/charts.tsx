"use client";

// M7 + rediseño 2026-10 — gráficas en HTML/CSS puro, sin librería. Valores siempre como texto
// (nunca solo color) y un `title` nativo como capa de hover mínima. Filas de barra: nombre y
// número arriba, barra de 8px abajo a todo el ancho (antes los nombres largos se cortaban).
import { Fragment, useState } from "react";
import type { DayBucket, HourBucket } from "./actions";

export const BLUE = "#2b8fd0";
export const ORANGE = "#d97a0b";
export const GREEN = "#1aa37a";
export const NAVY = "#141a6b";
const LIGHT = "#b8c6ee";
const DOW = ["domingo", "lunes", "martes", "miércoles", "jueves", "viernes", "sábado"];
const DOW_SHORT = ["dom", "lun", "mar", "mié", "jue", "vie", "sáb"];
const MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];

// "2026-09-21" -> "21 sep", sin pasar por Date (que lo leería en UTC y movería el día).
export function diaCorto(iso: string): string {
  const [, m, d] = iso.split("-").map(Number);
  return `${d} ${MESES[m - 1]}`;
}

function hora(h: number): { n: number; ap: string } {
  const hh = h % 24;
  return { n: hh % 12 === 0 ? 12 : hh % 12, ap: hh < 12 ? "am" : "pm" };
}
function horaTxt(h: number): string {
  const { n, ap } = hora(h);
  return `${n} ${ap}`;
}
// "de 4 a 5 pm" / "de 11 am a 12 pm"
function rango(h: number): string {
  const a = hora(h);
  const b = hora(h + 1);
  return a.ap === b.ap ? `de ${a.n} a ${b.n} ${b.ap}` : `de ${a.n} ${a.ap} a ${b.n} ${b.ap}`;
}

export function BarList<T extends { count: number }>({
  items,
  label,
  color,
  track = "#eef0f4",
  empty,
  limit,
}: {
  items: T[];
  label: (i: T) => string;
  color: string;
  track?: string;
  empty: string;
  limit?: number; // con más, «Ver las N» alterna entre el top y la lista completa
}) {
  const [all, setAll] = useState(false);
  if (items.length === 0) return <p className="m-0 text-sm text-rd-sub">{empty}</p>;
  const max = Math.max(...items.map((i) => i.count));
  const shown = limit && !all ? items.slice(0, limit) : items;
  return (
    <div className="flex flex-col gap-3">
      {shown.map((item, i) => (
        <div key={i} className="flex flex-col gap-1.5" title={`${label(item)}: ${item.count}`}>
          <div className="flex items-baseline justify-between gap-3">
            <span className="min-w-0 truncate text-sm font-medium">{label(item)}</span>
            <span className="shrink-0 text-sm font-bold">{item.count}</span>
          </div>
          <div className="h-2 rounded" style={{ background: track }}>
            <div className="h-full rounded" style={{ width: `${Math.max((item.count / max) * 100, 3)}%`, background: color }} />
          </div>
        </div>
      ))}
      {limit && items.length > limit && (
        <button type="button" onClick={() => setAll(!all)} className="min-h-[32px] self-start text-sm font-semibold text-rd-navy hover:text-rd-green">
          {all ? "Ver menos" : `Ver las ${items.length}`}
        </button>
      )}
    </div>
  );
}

export function PeakHoursHeatmap({ items }: { items: HourBucket[] }) {
  if (items.length === 0) return <p className="m-0 text-sm text-rd-sub">Sin datos en este rango.</p>;
  const byCell = new Map<string, number>();
  let peak = items[0];
  for (const it of items) {
    byCell.set(`${it.dow}-${it.hour}`, it.count);
    if (it.count > peak.count) peak = it;
  }
  const max = peak.count;
  const hours = Array.from({ length: 24 }, (_, h) => h);
  return (
    <div className="flex flex-col gap-3">
      <p className="m-0 text-[13px] text-rd-sub">
        Más oscuro = más mensajes. Pico: <b className="text-rd-ink">{DOW[peak.dow]} {rango(peak.hour)}</b> ({peak.count}).
      </p>
      <div className="overflow-x-auto">
        <div className="grid min-w-[480px] gap-[3px]" style={{ gridTemplateColumns: "36px repeat(24, minmax(0, 1fr))" }}>
          <div />
          {hours.map((h) => (
            <div key={h} className="whitespace-nowrap text-[11px] text-rd-sub">
              {h % 4 === 0 ? horaTxt(h) : ""}
            </div>
          ))}
          {DOW_SHORT.map((d, dow) => (
            <Fragment key={dow}>
              <div className="self-center text-[11px] text-rd-sub">{d}</div>
              {hours.map((h) => {
                const v = byCell.get(`${dow}-${h}`) ?? 0;
                return (
                  <div
                    key={h}
                    title={`${DOW[dow]} ${rango(h)}: ${v} mensaje${v === 1 ? "" : "s"}`}
                    className="aspect-square rounded-[3px]"
                    style={{ background: v ? `rgba(20,26,107,${0.18 + (0.82 * v) / max})` : "#eef0f5" }}
                  />
                );
              })}
            </Fragment>
          ))}
        </div>
      </div>
    </div>
  );
}

export function VolumeChart({ items }: { items: DayBucket[] }) {
  if (items.length === 0) return <p className="m-0 text-sm text-rd-sub">Sin datos en este rango.</p>;
  const max = Math.max(...items.map((d) => Math.max(d.conversations, d.messages)), 1);
  return (
    <div className="overflow-x-auto">
      <div className="flex min-w-max items-end">
        {items.map((d) => (
          <div key={d.day} className="flex min-w-[56px] flex-col items-center gap-1.5">
            <span className="whitespace-nowrap px-2 text-[11px] font-semibold text-rd-ink2">
              {d.conversations} · {d.messages}
            </span>
            <div className="flex h-[110px] w-full items-end justify-center gap-1 border-b border-rd-div">
              <div
                title={`${diaCorto(d.day)}: ${d.conversations} conversaciones`}
                className="w-3.5 rounded-t-[3px]"
                style={{ height: `${Math.max((d.conversations / max) * 100, d.conversations ? 2 : 0)}%`, background: NAVY }}
              />
              <div
                title={`${diaCorto(d.day)}: ${d.messages} mensajes`}
                className="w-3.5 rounded-t-[3px]"
                style={{ height: `${Math.max((d.messages / max) * 100, d.messages ? 2 : 0)}%`, background: LIGHT }}
              />
            </div>
            <span className="whitespace-nowrap px-2 text-[11px] text-rd-sub">{diaCorto(d.day)}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

export function VolumeLegend() {
  return (
    <div className="flex gap-3 text-xs text-rd-sub">
      <span className="flex items-center gap-1.5">
        <span className="h-2.5 w-2.5 rounded-sm" style={{ background: NAVY }} /> Conversaciones
      </span>
      <span className="flex items-center gap-1.5">
        <span className="h-2.5 w-2.5 rounded-sm" style={{ background: LIGHT }} /> Mensajes
      </span>
    </div>
  );
}
