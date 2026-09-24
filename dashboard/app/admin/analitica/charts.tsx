// M7 — gráficas en HTML/CSS puro, sin librería (mismo criterio que el resto del
// dashboard: sin dependencias nuevas, M10 es quien le da diseño final). Paleta y
// forma siguen la skill `dataviz`: un solo hue para magnitud (barras, heatmap),
// dos hues categóricos fijos (azul/naranja) cuando hay 2 series, valores siempre
// como texto (nunca solo color) y un `<title>` nativo como capa de hover mínima.
import { Fragment } from "react";
import type { Bucket, CategoryBucket, DayBucket, HourBucket, ProductBucket } from "./actions";

// Paleta de referencia de la skill dataviz (references/palette.md) para el
// tema claro del rediseño: dos hues categóricos (azul de marca / ámbar de
// warning) validados con scripts/validate_palette.js (todos los checks
// pasan, peor par ΔE 29 normal-vision), rampa secuencial de un solo hue
// (navy) clara→oscura para el heatmap, y textos slate-700/500 (>=4.5:1 sobre
// blanco, también verificado con el validador).
const BLUE = "#2294D0";
const ORANGE = "#D97706";
const SEQ_STEPS = ["#F2F4F9", "#DADCF1", "#ABAFE3", "#6970D3", "#2B33AB", "#0D1148"]; // 0..5
const TEXT_PRIMARY = "#3B4557";
const TEXT_SECONDARY = "#5A6378";
const TRACK = "#E6E9F2";
const DOW_LABELS = ["dom", "lun", "mar", "mié", "jue", "vie", "sáb"];

export function BarList({
  items,
  labelKey,
  color = BLUE,
  emptyText = "Sin datos en este rango.",
}: {
  items: { count: number }[];
  labelKey: (item: any) => string;
  color?: string;
  emptyText?: string;
}) {
  if (items.length === 0) return <p style={{ color: TEXT_SECONDARY }}>{emptyText}</p>;
  const max = Math.max(...items.map((i) => i.count));
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
      {items.map((item, i) => (
        <div key={i} style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <span
            style={{
              width: 200,
              flexShrink: 0,
              fontSize: 13,
              color: TEXT_PRIMARY,
              overflow: "hidden",
              textOverflow: "ellipsis",
              whiteSpace: "nowrap",
            }}
            title={labelKey(item)}
          >
            {labelKey(item)}
          </span>
          <div style={{ flex: 1, background: TRACK, borderRadius: 4, height: 16 }}>
            <div
              title={`${labelKey(item)}: ${item.count}`}
              style={{
                width: `${Math.max((item.count / max) * 100, 3)}%`,
                height: "100%",
                background: color,
                borderRadius: 4,
              }}
            />
          </div>
          <span style={{ width: 36, textAlign: "right", fontSize: 13, color: TEXT_SECONDARY }}>
            {item.count}
          </span>
        </div>
      ))}
    </div>
  );
}

export function TopSearches({ items }: { items: Bucket[] }) {
  return <BarList items={items} labelKey={(i: Bucket) => i.query} color={BLUE} />;
}

export function CategoriesChart({ items }: { items: CategoryBucket[] }) {
  return <BarList items={items} labelKey={(i: CategoryBucket) => i.category} color={BLUE} />;
}

export function ZeroResults({ items }: { items: Bucket[] }) {
  return (
    <BarList
      items={items}
      labelKey={(i: Bucket) => i.query}
      color={ORANGE}
      emptyText="Ninguna búsqueda se quedó sin resultado en este rango — buena señal."
    />
  );
}

export function HandoffTopics({ items }: { items: Bucket[] }) {
  return (
    <BarList
      items={items}
      labelKey={(i: Bucket) => i.query}
      color={ORANGE}
      emptyText="El asistente no mandó a nadie con un vendedor en este rango."
    />
  );
}

// M11 — carrito.
export function TopCartAdds({ items }: { items: ProductBucket[] }) {
  return (
    <BarList
      items={items}
      labelKey={(i: ProductBucket) => i.name}
      color={BLUE}
      emptyText="Nadie agregó nada al carrito en este rango."
    />
  );
}

export function ShownNotAdded({ items }: { items: ProductBucket[] }) {
  return (
    <BarList
      items={items}
      labelKey={(i: ProductBucket) => i.name}
      color={ORANGE}
      emptyText="Todo lo que se mostró también se agregó al carrito — buena señal."
    />
  );
}

// M11 — ventas: número + label, mismo criterio de la sección de arriba (un
// solo hue, valor siempre como texto). No hay componente de KPI en el
// dashboard todavía; con 3-6 números no amerita más que un grid.
export function StatTiles({ tiles }: { tiles: { label: string; value: string }[] }) {
  return (
    <div style={{ display: "flex", flexDirection: "column" }}>
      {tiles.map((t, i) => (
        <div
          key={t.label}
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 16,
            padding: "12px 0",
            borderTop: i === 0 ? "none" : `1px solid ${TRACK}`,
          }}
        >
          <span style={{ fontSize: 14, color: TEXT_PRIMARY }}>{t.label}</span>
          <span style={{ fontSize: 18, fontWeight: 600, color: TEXT_PRIMARY, whiteSpace: "nowrap" }}>{t.value}</span>
        </div>
      ))}
    </div>
  );
}

function seqColor(count: number, max: number): string {
  if (count === 0 || max === 0) return SEQ_STEPS[0];
  const step = Math.min(SEQ_STEPS.length - 1, 1 + Math.floor((count / max) * (SEQ_STEPS.length - 2)));
  return SEQ_STEPS[step];
}

export function PeakHoursHeatmap({ items }: { items: HourBucket[] }) {
  if (items.length === 0) return <p style={{ color: TEXT_SECONDARY }}>Sin datos en este rango.</p>;
  const byCell = new Map<string, number>();
  let max = 0;
  for (const { dow, hour, count } of items) {
    byCell.set(`${dow}-${hour}`, count);
    if (count > max) max = count;
  }
  const hours = Array.from({ length: 24 }, (_, h) => h);
  return (
    <div style={{ overflowX: "auto" }}>
      <div style={{ display: "grid", gridTemplateColumns: `32px repeat(24, 16px)`, gap: 2, width: "max-content" }}>
        <div />
        {hours.map((h) => (
          <div key={h} style={{ fontSize: 9, color: TEXT_SECONDARY, textAlign: "center" }}>
            {h % 4 === 0 ? h : ""}
          </div>
        ))}
        {DOW_LABELS.map((label, dow) => (
          <Fragment key={dow}>
            <div style={{ fontSize: 11, color: TEXT_SECONDARY, alignSelf: "center" }}>{label}</div>
            {hours.map((h) => {
              const count = byCell.get(`${dow}-${h}`) ?? 0;
              return (
                <div
                  key={h}
                  title={`${label} ${h}:00 — ${count} mensaje(s)`}
                  style={{ width: 16, height: 16, borderRadius: 2, background: seqColor(count, max) }}
                />
              );
            })}
          </Fragment>
        ))}
      </div>
      <p style={{ fontSize: 12, color: TEXT_SECONDARY, marginTop: 6 }}>
        Más oscuro = más mensajes de clientes en esa hora. Máximo en el rango: {max}.
      </p>
    </div>
  );
}

export function VolumeChart({ items }: { items: DayBucket[] }) {
  if (items.length === 0) return <p style={{ color: TEXT_SECONDARY }}>Sin datos en este rango.</p>;
  const max = Math.max(...items.map((d) => Math.max(d.conversations, d.messages)));
  return (
    <div>
      <div style={{ display: "flex", gap: 12, fontSize: 12, color: TEXT_SECONDARY, marginBottom: 8 }}>
        <span>
          <span style={{ display: "inline-block", width: 10, height: 10, background: BLUE, borderRadius: 2, marginRight: 4 }} />
          Conversaciones
        </span>
        <span>
          <span style={{ display: "inline-block", width: 10, height: 10, background: ORANGE, borderRadius: 2, marginRight: 4 }} />
          Mensajes
        </span>
      </div>
      <div style={{ display: "flex", alignItems: "flex-end", gap: 16, height: 140, overflowX: "auto", borderBottom: `1px solid ${TRACK}` }}>
        {items.map((d) => (
          <div key={d.day} style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 6, flexShrink: 0 }}>
            <div style={{ display: "flex", alignItems: "flex-end", gap: 3, height: 110 }}>
              <div
                title={`${d.day} — ${d.conversations} conversaciones`}
                style={{
                  width: 14,
                  height: `${Math.max((d.conversations / max) * 100, d.conversations > 0 ? 2 : 0)}%`,
                  background: BLUE,
                  borderRadius: "4px 4px 0 0",
                }}
              />
              <div
                title={`${d.day} — ${d.messages} mensajes`}
                style={{
                  width: 14,
                  height: `${Math.max((d.messages / max) * 100, d.messages > 0 ? 2 : 0)}%`,
                  background: ORANGE,
                  borderRadius: "4px 4px 0 0",
                }}
              />
            </div>
            <span style={{ fontSize: 11, color: TEXT_SECONDARY, whiteSpace: "nowrap" }}>
              {d.day.slice(5)}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}
