import Link from "next/link";
import { apiGet } from "@/lib/api";
import { QrCard, type QrStore } from "./qr-card";

// M4: un QR por sucursal. El contenido del QR es función pura de
// tenants.slug + stores.qr_token — se dibuja en el browser, no se guarda nada.
// La salida (SVG + colores + logo) alimenta un paso manual en Claude Design.
// ponytail: estilos inline como el resto de /superadmin — Tailwind no está instalado.

export const dynamic = "force-dynamic";

// M9: ?tenant=<slug> filtra a las sucursales de un solo tenant — el link "QRs de
// esta cadena" de /superadmin/{tid} apunta aquí en vez de duplicar la pantalla.
export default async function QrPage({ searchParams }: { searchParams: { tenant?: string } }) {
  let allStores: QrStore[] = [];
  let error = "";
  try {
    allStores = await apiGet<QrStore[]>("/api/admin/stores");
  } catch (e) {
    error = String(e);
  }
  const tenant = searchParams.tenant;
  const stores = tenant ? allStores.filter((s) => s.tenant_slug === tenant) : allStores;

  return (
    <main style={{ padding: 24, fontFamily: "system-ui, sans-serif", maxWidth: 820 }}>
      <Link href="/superadmin">← Tenants</Link>
      <h1>QRs por sucursal</h1>
      <p style={{ color: "#666" }}>
        Descarga el SVG y pásalo a Claude Design para componer el cartel. El logo y los
        colores vienen de M5; si aún no existen, se llenan a mano.
      </p>
      {tenant && (
        <p>
          Mostrando solo <b>{tenant}</b> — <Link href="/superadmin/qr">ver todas →</Link>
        </p>
      )}
      {error && <pre style={{ color: "#c00" }}>{error}</pre>}
      {stores.map((s) => (
        <QrCard key={s.id} store={s} />
      ))}
      {stores.length === 0 && !error && <p>Sin sucursales todavía.</p>}
    </main>
  );
}
