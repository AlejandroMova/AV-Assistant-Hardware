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

  const pill = "rounded-full px-4 py-2.5 text-sm font-semibold text-white no-underline shadow-lg shadow-black/20 transition-opacity hover:opacity-90";

  return (
    <div className="fixed bottom-5 right-5 z-[1000] flex flex-col items-end gap-2">
      {wa && (
        <a href={wa} target="_blank" rel="noopener noreferrer" className={pill} style={{ background: "#25d366" }}>
          WhatsApp
        </a>
      )}
      <a href={mail} className={`${pill} bg-brand-navy`}>
        Correo
      </a>
    </div>
  );
}
