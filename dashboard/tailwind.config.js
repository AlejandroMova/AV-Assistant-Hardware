/** @type {import('tailwindcss').Config} */
// M10 — tokens de color/tipografía copiados A MANO de los VALORES de
// av-landing/tailwind.config.cjs (ver CLAUDE.md "Diseño visual"): es referencia
// visual, no una dependencia de build, así que no se importa ese archivo.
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
        accent: {
          DEFAULT: "hsl(var(--accent))",
          foreground: "hsl(var(--accent-foreground))",
        },
        popover: {
          DEFAULT: "hsl(var(--popover))",
          foreground: "hsl(var(--popover-foreground))",
        },
        card: {
          DEFAULT: "hsl(var(--card))",
          foreground: "hsl(var(--card-foreground))",
        },
      },
      borderRadius: {
        lg: "var(--radius)",
        md: "calc(var(--radius) - 2px)",
        sm: "calc(var(--radius) - 4px)",
      },
    },
  },
  plugins: [require("tailwindcss-animate")],
};
