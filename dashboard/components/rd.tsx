import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

// Rediseño 2026-10 (handoff admin): piezas de las pantallas rediseñadas (Marca, Tiendas y en
// línea, Pagos y facturas, Analítica, Campañas, Órdenes). Las demás pantallas siguen con los
// componentes de components/ui sin cambios, por eso esto va aparte y no los modifica.
// Sin "use client" a propósito (no usa hooks): así las páginas del servidor reciben las clases
// rd* como texto; desde un "use client" llegarían como referencia de cliente y no como string.

export const rdInput =
  "h-[46px] w-full rounded-[10px] border border-rd-input bg-white px-[14px] text-[15px] text-rd-ink placeholder:text-rd-dis focus:border-rd-green focus:outline-none focus:ring-[3px] focus:ring-rd-green/20 disabled:opacity-60";
export const rdTextarea =
  "w-full resize-y rounded-[10px] border border-rd-input bg-white px-[14px] py-3 text-[15px] leading-normal text-rd-ink placeholder:text-rd-dis focus:border-rd-green focus:outline-none focus:ring-[3px] focus:ring-rd-green/20";
export const rdBtn =
  "inline-flex h-[46px] shrink-0 items-center justify-center gap-2 rounded-[10px] bg-rd-navy px-6 text-[15px] font-semibold text-white hover:bg-rd-navyh disabled:opacity-60";
export const rdBtnSecondary =
  "inline-flex h-[46px] shrink-0 items-center justify-center gap-2 rounded-[10px] border border-rd-input bg-white px-5 text-[15px] font-semibold text-rd-ink hover:bg-rd-bg disabled:opacity-60";
export const rdCard = "rounded-[14px] border border-rd-line bg-white";

// Fondo gris de las pantallas rediseñadas + contenedor centrado (1060 formularios, 1220 Marca/Analítica).
export function RdPage({ wide, className, children }: { wide?: boolean; className?: string; children: ReactNode }) {
  return (
    <div className="min-h-full bg-rd-bg font-rd text-rd-ink">
      <div
        className={cn(
          "mx-auto flex w-full flex-col gap-6 px-4 pb-12 pt-6 min-[900px]:gap-7 min-[900px]:px-12 min-[900px]:pb-16 min-[900px]:pt-10",
          wide ? "max-w-[1220px]" : "max-w-[1060px]",
          className,
        )}
      >
        {children}
      </div>
    </div>
  );
}

export function RdHeader({ title, desc, back, action }: { title: ReactNode; desc?: ReactNode; back?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-4">
      <div className="flex max-w-[640px] flex-col gap-1.5">
        {back}
        <h1 className="m-0 text-[28px] font-bold leading-tight">{title}</h1>
        {desc && <p className="m-0 text-base leading-normal text-rd-sub">{desc}</p>}
      </div>
      {action}
    </div>
  );
}

// Tarjeta de sección numerada: número, título y para qué sirve a la izquierda; campos a la derecha.
// Con flex-wrap la columna izquierda queda arriba en pantallas angostas, sin media queries.
export function RdSection({ n, title, desc, children }: { n: number; title: string; desc?: string; children: ReactNode }) {
  return (
    <section className={cn(rdCard, "flex flex-wrap gap-x-10 gap-y-5 p-5 min-[900px]:p-7")}>
      <div className="flex max-w-[240px] flex-[1_1_180px] flex-col gap-2">
        <span className="flex h-[30px] w-[30px] items-center justify-center rounded-full bg-rd-navy text-sm font-bold text-white">{n}</span>
        <h2 className="m-0 text-lg font-bold">{title}</h2>
        {desc && <p className="m-0 text-sm leading-normal text-rd-sub">{desc}</p>}
      </div>
      <div className="flex min-w-0 flex-[999_1_300px] flex-col gap-[22px]">{children}</div>
    </section>
  );
}

// Label 600 14px; lo opcional va en el label («· opcional»). `hintTop`: la ayuda va antes del campo.
export function RdField({
  label,
  htmlFor,
  optional,
  hint,
  hintTop,
  right,
  error,
  children,
}: {
  label: ReactNode;
  htmlFor?: string;
  optional?: string | boolean;
  hint?: ReactNode;
  hintTop?: boolean;
  right?: ReactNode;
  error?: string;
  children: ReactNode;
}) {
  const help = hint && <p className="m-0 text-[13px] leading-[1.45] text-rd-sub">{hint}</p>;
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <div className="flex items-baseline justify-between gap-3">
        <label htmlFor={htmlFor} className="text-sm font-semibold text-rd-ink">
          {label}
          {optional && <span className="font-normal text-rd-sub"> · {optional === true ? "opcional" : optional}</span>}
        </label>
        {right}
      </div>
      {hintTop && help}
      {children}
      {!hintTop && help}
      {error && <p className="m-0 text-[13px] text-destructive">{error}</p>}
    </div>
  );
}

// Pares de campos que se apilan solos en celular.
export function RdPair({ children }: { children: ReactNode }) {
  return <div className="grid gap-5 [grid-template-columns:repeat(auto-fit,minmax(220px,1fr))]">{children}</div>;
}

// Interruptor 46×28 en lugar de casilla. Con `name`, manda "on" en el formulario como una casilla.
export function RdSwitch({
  checked,
  onChange,
  disabled,
  name,
  label,
}: {
  checked: boolean;
  onChange: (v: boolean) => void;
  disabled?: boolean;
  name?: string;
  label: string;
}) {
  return (
    <>
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        aria-label={label}
        disabled={disabled}
        onClick={() => onChange(!checked)}
        className={cn(
          "relative h-7 w-[46px] shrink-0 rounded-[14px] transition-[background] duration-150 disabled:opacity-60",
          checked ? "bg-rd-green" : "bg-rd-off",
        )}
      >
        <span
          className={cn(
            "absolute top-1 h-5 w-5 rounded-full bg-white shadow-sm transition-[left] duration-150",
            checked ? "left-[22px]" : "left-1",
          )}
        />
      </button>
      {name && checked && <input type="hidden" name={name} value="on" />}
    </>
  );
}

// Caja gris con el texto a la izquierda y el interruptor a la derecha.
export function RdSwitchRow({
  title,
  desc,
  children,
}: {
  title: ReactNode;
  desc?: ReactNode;
  children: ReactNode; // el RdSwitch (y lo que vaya junto, p. ej. un select)
}) {
  return (
    <div className="flex items-center justify-between gap-4 rounded-[10px] bg-rd-bg p-4">
      <div className="flex min-w-0 flex-col gap-0.5">
        <span className="text-[15px] font-semibold">{title}</span>
        {desc && <span className="text-[13px] leading-[1.45] text-rd-sub">{desc}</span>}
      </div>
      <div className="flex shrink-0 items-center gap-3">{children}</div>
    </div>
  );
}

// Control segmentado (2 o más valores).
export function RdSegmented<T extends string>({
  options,
  value,
  onChange,
  label,
}: {
  options: { value: T; label: string }[];
  value: T;
  onChange: (v: T) => void;
  label: string;
}) {
  return (
    <div role="radiogroup" aria-label={label} className="inline-flex max-w-full flex-wrap gap-1 rounded-[10px] bg-rd-seg p-1">
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          role="radio"
          aria-checked={o.value === value}
          onClick={() => onChange(o.value)}
          className={cn(
            "min-h-[38px] rounded-[7px] px-4 text-sm font-semibold",
            o.value === value ? "bg-white text-rd-ink shadow-[0_1px_2px_rgba(0,0,0,.08)]" : "text-rd-sub hover:text-rd-ink",
          )}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

// Mensaje de resultado al guardar (verde o rojo).
export function RdMsg({ msg }: { msg: { ok: boolean; text: string } | null }) {
  if (!msg) return null;
  return <p className={cn("m-0 text-sm", msg.ok ? "text-rd-green" : "text-destructive")}>{msg.text}</p>;
}

// Barra fija abajo con degradado del fondo (formularios que guardan todo junto).
export function RdStickyBar({ children }: { children: ReactNode }) {
  return (
    <div className="sticky bottom-0 z-[5] -mx-4 flex flex-wrap items-center justify-end gap-3 bg-gradient-to-t from-rd-bg from-60% to-transparent px-4 pb-4 pt-8 min-[900px]:-mx-12 min-[900px]:px-12">
      {children}
    </div>
  );
}

export function RdError({ children }: { children: ReactNode }) {
  return <div className="rounded-[12px] border border-destructive/40 bg-destructive/5 px-4 py-3 text-sm text-destructive">{children}</div>;
}
