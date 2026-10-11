/** @type {import('tailwindcss').Config} */
// Rediseño Alta Vision — tokens de color/tipografía copiados A MANO de
// handoff/tokens.css y handoff/tailwind.config.js (carpeta de rediseño
// entregada para app.altavision.ai): es referencia visual, no una
// dependencia de build, así que no se importa ese archivo.
module.exports = {
  content: [
    "./app/**/*.{ts,tsx}",
    "./components/**/*.{ts,tsx}",
  ],
  theme: {
    extend: {
      fontFamily: {
        sans: ["var(--font-ibm-plex-sans)", "system-ui", "sans-serif"],
        display: ["var(--font-space-grotesk)", "system-ui", "sans-serif"],
        mono: ["var(--font-ibm-plex-mono)", "ui-monospace", "monospace"],
        // Rediseño 2026-10 (handoff admin): solo barra lateral y pantallas rediseñadas.
        rd: ["var(--font-figtree)", "system-ui", "sans-serif"],
        rdmono: ["var(--font-jetbrains-mono)", "ui-monospace", "monospace"],
      },
      colors: {
        // Rediseño 2026-10 (handoff admin, "Design Tokens"): colores de la barra lateral y de las
        // pantallas rediseñadas. Aparte de los tokens de shadcn para no tocar las demás pantallas.
        rd: {
          navy: "#141a6b",
          navyh: "#0c1150",
          ink: "#0f1535",
          ink2: "#3b4266",
          sub: "#5b6280",
          dis: "#8a90a8",
          lav: "#8f96d6",
          lav2: "#aab0e6",
          lav3: "#c9cdf0",
          green: "#1aa37a",
          orange: "#d97a0b",
          orangebg: "#f6efe3",
          orangebd: "#f0d9b4",
          warnbg: "#fdf6ec",
          warntx: "#8a5a10",
          blue: "#2b8fd0",
          bluel: "#b8c6ee",
          bg: "#f6f7fa",
          line: "#e3e6ee",
          input: "#d7dbe6",
          div: "#eef0f4",
          seg: "#f0f1f5",
          note: "#eef0f7",
          off: "#c9cdd9",
          col: "#eceef3",
        },
        // Navy de marca, fuera de las CSS vars: el resto del tema es claro,
        // pero el sidebar (dashboard-shell.tsx / nav-link.tsx) es el único
        // bloque grande en navy, per handoff/CLAUDE.md ("app").
        navy: { 900: "#0D1148", 700: "#1A2060", 600: "#2A3070" },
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
        // `accent` = DEFAULT/foreground de shadcn (superficie de hover, lee las
        // CSS vars) + la rampa verde-azul de marca (400 = av-teal-400 #2EDAA6,
        // 600 = av-teal-ink #0F9C7E, el acento legible sobre blanco) para tiles
        // de icono, badges de plan/estado y etiquetas mono sobre el sidebar navy.
        accent: {
          DEFAULT: "hsl(var(--accent))",
          foreground: "hsl(var(--accent-foreground))",
          50: "#EAFBF6",
          100: "#D3F6EC",
          200: "#A8ECDA",
          300: "#6FDDC0",
          400: "#2EDAA6",
          500: "#17B48D",
          600: "#0F9C7E",
          700: "#0C7C65",
          800: "#0A5F4D",
          900: "#073F33",
          950: "#042722",
        },
        success: {
          50: "#EAF9F4",
          100: "#D2F3E7",
          200: "#A6E7D0",
          500: "#0D8169",
          600: "#0E7A66",
          700: "#0F7A63",
          800: "#0B5C4B",
        },
        warning: {
          50: "#FDF1E7",
          100: "#FBE3CE",
          200: "#F5C89C",
          500: "#D1852F",
          600: "#B96D24",
          700: "#A05B20",
          800: "#7A4419",
        },
      },
      borderRadius: {
        lg: "var(--radius)",
        md: "calc(var(--radius) - 2px)",
        sm: "calc(var(--radius) - 4px)",
      },
      boxShadow: {
        // Sombras suaves con tinte navy, como av-shadow-card/float de tokens.css
        // — menos duras que el `shadow` default de Tailwind.
        soft: "0 1px 2px 0 rgba(13, 17, 72, 0.06), 0 1px 3px 0 rgba(13, 17, 72, 0.08)",
        "soft-md": "0 2px 4px -1px rgba(13, 17, 72, 0.06), 0 4px 8px -2px rgba(13, 17, 72, 0.08)",
        "soft-lg": "0 8px 20px -12px rgba(13, 17, 72, 0.25)",
      },
    },
  },
  plugins: [require("tailwindcss-animate")],
};
