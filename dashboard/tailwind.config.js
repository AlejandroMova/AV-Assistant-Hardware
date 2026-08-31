/** @type {import('tailwindcss').Config} */
// M10 (redo) — tokens de color/tipografía copiados A MANO de los VALORES de
// av-landing/tailwind.config.cjs y del NIVEL DE PULIDO de AV-Platform/frontend
// (ver CLAUDE.md "Diseño visual"): es referencia visual, no una dependencia de
// build, así que no se importa ninguno de los dos archivos.
module.exports = {
  content: [
    "./app/**/*.{ts,tsx}",
    "./components/**/*.{ts,tsx}",
  ],
  theme: {
    extend: {
      fontFamily: {
        sans: ["var(--font-inter)", "system-ui", "sans-serif"],
        mono: ["var(--font-jetbrains-mono)", "ui-monospace", "monospace"],
      },
      colors: {
        // Paleta cruda de av-landing, disponible como brand-* para casos puntuales
        // (p. ej. el color picker de /admin/marca sigue siendo libre, no de marca).
        brand: {
          paper: "#FFFFFF",
          cream: "#F7F7F5",
          white: "#FFFFFF",
          ink: "#0A0A0A",
          ink2: "#1C1C1C",
          muted: "#5B6478",
          mute2: "#8A93A6",
          rule: "#E5E5E3",
          ruleHi: "#C4C4C2",
          signal: "#2bbffe",
          sigBright: "#2edaa6",
          navy: "#091147",
          accent: "#2bbffe",
          blue: "#091147",
          cyan: "#6cd0f2",
          violet: "#c2f1ff",
        },
        // shadcn/ui — leen de las CSS vars en app/globals.css, ya mapeadas a los
        // mismos tokens de arriba (primary = navy, accent = signal, etc).
        border: "hsl(var(--border))",
        input: "hsl(var(--input))",
        ring: "hsl(var(--ring))",
        background: "hsl(var(--background))",
        foreground: "hsl(var(--foreground))",
        primary: {
          DEFAULT: "hsl(var(--primary))",
          foreground: "hsl(var(--primary-foreground))",
        },
        secondary: {
          DEFAULT: "hsl(var(--secondary))",
          foreground: "hsl(var(--secondary-foreground))",
        },
        destructive: {
          DEFAULT: "hsl(var(--destructive))",
          foreground: "hsl(var(--destructive-foreground))",
        },
        muted: {
          DEFAULT: "hsl(var(--muted))",
          foreground: "hsl(var(--muted-foreground))",
        },
        popover: {
          DEFAULT: "hsl(var(--popover))",
          foreground: "hsl(var(--popover-foreground))",
        },
        card: {
          DEFAULT: "hsl(var(--card))",
          foreground: "hsl(var(--card-foreground))",
        },
        // Escalas de AV-Platform/frontend/tailwind.config.js (dashboard hermano en
        // producción) — mismo nivel de pulido: tiles de icono, badges de plan/estado
        // y el pill activo del sidebar necesitan una rampa completa, no solo el hex
        // suelto de av-landing. `accent` = DEFAULT/foreground de shadcn (superficie
        // de hover, lee las CSS vars) + los pasos numéricos del azul de marca
        // (accent-500 = #2BBFFE) para tiles de icono, badges y el pill del sidebar.
        accent: {
          DEFAULT: "hsl(var(--accent))",
          foreground: "hsl(var(--accent-foreground))",
          50: "#DAF7FF",
          100: "#C2F1FF",
          200: "#97E0F8",
          300: "#6CD0F2",
          400: "#4CC8F8",
          500: "#2BBFFE",
          600: "#2294D0",
          700: "#1A68A2",
          800: "#123C75",
          900: "#091147",
          950: "#050A2B",
        },
        success: {
          50: "#ECFDF5",
          100: "#D1FAE5",
          200: "#A7F3D0",
          500: "#10B981",
          600: "#059669",
          700: "#047857",
          800: "#065F46",
        },
        warning: {
          50: "#FFFBEB",
          100: "#FEF3C7",
          200: "#FDE68A",
          500: "#F59E0B",
          600: "#D97706",
          700: "#B45309",
          800: "#92400E",
        },
      },
      borderRadius: {
        lg: "var(--radius)",
        md: "calc(var(--radius) - 2px)",
        sm: "calc(var(--radius) - 4px)",
      },
      boxShadow: {
        // Sombras suaves de AV-Platform — menos duras que el `shadow` default de
        // Tailwind, mismo criterio "Bitso-cálido" de su config.
        soft: "0 1px 2px 0 rgba(15, 23, 42, 0.04), 0 1px 3px 0 rgba(15, 23, 42, 0.06)",
        "soft-md": "0 2px 4px -1px rgba(15, 23, 42, 0.04), 0 4px 8px -2px rgba(15, 23, 42, 0.06)",
        "soft-lg": "0 4px 8px -2px rgba(15, 23, 42, 0.05), 0 12px 24px -4px rgba(15, 23, 42, 0.08)",
      },
    },
  },
  plugins: [require("tailwindcss-animate")],
};
