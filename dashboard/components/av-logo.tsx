"use client";

import { useEffect, useRef, type CSSProperties } from "react";

// Logo de Alta Vision (handoff_logo/logo-animado.html) hecho componente; estilos en app/av-logo.css.
// motion: "entry" = entrada + reposo (pantalla de login), "idle" = solo reposo (parpadeo + mirada),
// "loading" = reposo rápido, para loaders; sin motion = estático (sidebar).
// follow: en escritorio las pupilas siguen el cursor y a los 1.8 s sin moverlo vuelven al ciclo.
// El mismo componente vive en av-landing/src/components/AvLogo.jsx.
export function AvLogo({
  light = false,
  motion,
  follow = false,
  word = true,
  label = "altavision",
  className = "",
  style,
}: {
  light?: boolean;
  motion?: "entry" | "idle" | "loading";
  follow?: boolean;
  word?: boolean;
  label?: string;
  className?: string;
  style?: CSSProperties;
}) {
  const ref = useRef<HTMLSpanElement>(null);

  useEffect(() => {
    if (!follow || !ref.current) return;
    if (matchMedia("(prefers-reduced-motion: reduce)").matches || !matchMedia("(hover: hover)").matches) return;
    const lockup = ref.current;
    const mark = lockup.querySelector(".av-mark")!;
    const pupils = lockup.querySelectorAll(".av-follow");
    let idle: ReturnType<typeof setTimeout>;
    const onMove = (e: PointerEvent) => {
      const r = mark.getBoundingClientRect();
      const dx = e.clientX - (r.left + r.width / 2), dy = e.clientY - (r.top + r.height / 2);
      const a = Math.atan2(dy, dx), d = Math.min(Math.hypot(dx, dy) / 120, 1);
      // la pupila en reposo ya mira arriba-derecha (+4,-3.5): la regresamos al centro y la movemos hacia el cursor
      const x = -4 + Math.cos(a) * 4.2 * d, y = 3.5 + Math.sin(a) * 4.2 * d;
      lockup.classList.add("is-following");
      pupils.forEach((p) => p.setAttribute("transform", `translate(${x.toFixed(2)} ${y.toFixed(2)})`));
      clearTimeout(idle);
      idle = setTimeout(() => {
        lockup.classList.remove("is-following");
        pupils.forEach((p) => p.removeAttribute("transform"));
      }, 1800);
    };
    addEventListener("pointermove", onMove, { passive: true });
    return () => {
      removeEventListener("pointermove", onMove);
      clearTimeout(idle);
    };
  }, [follow]);

  const motionClass = motion ? { entry: "is-animated", idle: "is-idle", loading: "is-loading" }[motion] : "";
  const pupil = light ? 5 : 5.5;
  return (
    <span
      ref={ref}
      role="img"
      aria-label={label}
      className={`av-lockup ${light ? "av-light" : ""} ${motionClass} ${className}`}
      style={style}
    >
      <svg className="av-mark" viewBox="0 0 64 56" aria-hidden="true">
        {/* la rotación fija de −4° va en su propio <g>: el transform de CSS de los grupos animados la sobrescribiría */}
        <g className="av-hat-drop"><g className="av-hat-tip"><g transform="rotate(-4 32 24)">
          <path className="av-dome" d="M12 24a20 17 0 0 1 40 0z" />
          <rect className="av-ridge" x="29" y="6" width="6" height="16" rx="2" />
          <rect className="av-brim" x="6" y="21" width="52" height="6" rx="3" />
        </g></g></g>
        <Eye side="l" cx={21} cy={41} pupil={pupil} />
        <Eye side="r" cx={43} cy={39} pupil={pupil} />
      </svg>
      {word && <span className="av-word" aria-hidden="true">alta vision</span>}
    </span>
  );
}

// Pupila desplazada (+4, −3.5): en el logo estático siempre mira arriba-derecha.
function Eye({ side, cx, cy, pupil }: { side: "l" | "r"; cx: number; cy: number; pupil: number }) {
  return (
    <g className={`av-eye av-eye-${side}`}><g className="av-blink">
      <circle className="av-white" cx={cx} cy={cy} r="10" />
      <g className="av-look"><g className="av-follow">
        <circle className="av-pupil-dot" cx={cx + 4} cy={cy - 3.5} r={pupil} />
        <circle className="av-shine" cx={cx + 5.8} cy={cy - 5.3} r="1.8" />
      </g></g>
    </g></g>
  );
}

// Loader de página (app/*/loading.tsx): el símbolo parpadeando y mirando, centrado en el área de contenido.
export function AvLoader() {
  return (
    <div className="flex min-h-[60vh] items-center justify-center" role="status">
      <AvLogo light motion="loading" word={false} label="Cargando" style={{ fontSize: 40 }} />
    </div>
  );
}
