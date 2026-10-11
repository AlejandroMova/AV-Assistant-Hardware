import { Space_Grotesk, IBM_Plex_Sans, IBM_Plex_Mono, Figtree, JetBrains_Mono } from "next/font/google";
import "./globals.css";
import "./av-logo.css";

// Rediseño Alta Vision — Space Grotesk (títulos), IBM Plex Sans (texto/UI) e
// IBM Plex Mono (etiquetas), los valores reales de handoff/tokens.css.
// next/font los autohospeda en build, sin llamada a Google Fonts en runtime.
const spaceGrotesk = Space_Grotesk({
  subsets: ["latin"],
  weight: ["500", "700"],
  variable: "--font-space-grotesk",
});
const ibmPlexSans = IBM_Plex_Sans({
  subsets: ["latin"],
  weight: ["400", "500", "600"],
  variable: "--font-ibm-plex-sans",
});
const ibmPlexMono = IBM_Plex_Mono({
  subsets: ["latin"],
  weight: ["400", "500"],
  variable: "--font-ibm-plex-mono",
});

// Rediseño 2026-10 (handoff admin): Figtree + JetBrains Mono, solo en la barra lateral y en las
// pantallas rediseñadas (clase font-rd); las demás siguen con IBM Plex.
const figtree = Figtree({
  subsets: ["latin"],
  weight: ["400", "500", "600", "700"],
  variable: "--font-figtree",
});
const jetbrainsMono = JetBrains_Mono({
  subsets: ["latin"],
  weight: ["400", "500"],
  variable: "--font-jetbrains-mono",
});

export const metadata = { title: "altavision — dashboard" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html
      lang="es"
      className={`${spaceGrotesk.variable} ${ibmPlexSans.variable} ${ibmPlexMono.variable} ${figtree.variable} ${jetbrainsMono.variable}`}
    >
      <body className="m-0 font-sans antialiased">{children}</body>
    </html>
  );
}
