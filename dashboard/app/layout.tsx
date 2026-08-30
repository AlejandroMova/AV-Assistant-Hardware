import { Inter, JetBrains_Mono } from "next/font/google";
import "./globals.css";

// M10 — Inter + JetBrains Mono son los valores reales de av-landing/tailwind.config.cjs
// (fontFamily.serif/display/body -> Inter, fontFamily.mono -> JetBrains Mono).
// next/font los autohospeda en build, sin llamada a Google Fonts en runtime.
const inter = Inter({ subsets: ["latin"], variable: "--font-inter" });
const jetbrainsMono = JetBrains_Mono({ subsets: ["latin"], variable: "--font-jetbrains-mono" });

export const metadata = { title: "altavision — dashboard" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="es" className={`${inter.variable} ${jetbrainsMono.variable}`}>
      <body className="m-0 font-sans antialiased">{children}</body>
    </html>
  );
}
