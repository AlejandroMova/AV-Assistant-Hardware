/** @type {import('next').NextConfig} */
const nextConfig = {
  // M13: los PDFs de fichas técnicas pasan por una Server Action (el default es 1 MB).
  // Mismo tope que documentos_routes.MAX_PDF_BYTES, + margen del FormData.
  experimental: { serverActions: { bodySizeLimit: "11mb" } },
  // M2: el QR de una sucursal apunta a https://<tenant>.altavision.ai/<token>.
  // El token es exactamente 8 chars base32 (a-z2-7 — b32encode de 5 bytes, sin
  // padding); se reescribe al chat estático, que lo lee de ?t= y con él pide
  // /public/config y postea a /chat. {8} exacto para no capturar /superadmin.
  async rewrites() {
    return [
      { source: "/:token([a-z2-7]{8})", destination: "/chat.html?t=:token" },
    ];
  },
};

export default nextConfig;
