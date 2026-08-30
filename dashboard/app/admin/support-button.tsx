import type { CSSProperties } from "react";

// M8 — botón flotante de soporte. ~30 líneas: dos links (WhatsApp + mailto),
// sin estado ni JS de cliente, así que no necesita "use client".
const WHATSAPP_NUMBER = process.env.SUPPORT_WHATSAPP ?? "";
const SUPPORT_EMAIL = process.env.SUPPORT_EMAIL || "soporte@altavision.ai";

export function SupportButton({
  tenant,
  storeNames,
}: {
  tenant: string | null;
  storeNames: string[];
}) {
  const quien = tenant ? `${tenant}${storeNames.length ? ` (${storeNames.join(", ")})` : ""}` : null;
  const mensaje = quien
    ? `Hola, soy de ${quien}. Necesito ayuda con...`
    : "Hola, necesito ayuda con el dashboard de altavision.";

  // ponytail: sin número configurado (dev/local) el pill de WhatsApp no aparece,
  // igual que Vercel Blob (M5) o Auth0 (M0) en stub — mailto siempre funciona.
  const wa = WHATSAPP_NUMBER
    ? `https://wa.me/${WHATSAPP_NUMBER}?text=${encodeURIComponent(mensaje)}`
    : null;
  const mail = `mailto:${SUPPORT_EMAIL}?subject=${encodeURIComponent(
    quien ? `Soporte — ${quien}` : "Soporte",
  )}&body=${encodeURIComponent(mensaje)}`;

  return (
    <div style={wrap}>
      {wa && (
        <a href={wa} target="_blank" rel="noopener noreferrer" style={pill("#25d366")}>
          WhatsApp
        </a>
      )}
      <a href={mail} style={pill("#091147")}>
        Correo
      </a>
    </div>
  );
}

const wrap: CSSProperties = {
  position: "fixed",
  bottom: 20,
  right: 20,
  display: "flex",
  flexDirection: "column",
  gap: 8,
  alignItems: "flex-end",
  zIndex: 1000,
};

function pill(bg: string): CSSProperties {
  return {
    padding: "10px 16px",
    borderRadius: 999,
    background: bg,
    color: "#fff",
    textDecoration: "none",
    fontSize: 14,
    fontWeight: 600,
    boxShadow: "0 2px 8px rgba(0,0,0,0.25)",
  };
}
