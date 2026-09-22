import Link from "next/link";
import { ArrowLeft, QrCode } from "lucide-react";
import { apiGet } from "@/lib/api";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { QrCard, type QrStore } from "./qr-card";

// M4: un QR por sucursal. El contenido del QR es función pura de
// tenants.slug + stores.qr_token — se dibuja en el browser, no se guarda nada.
// La salida (SVG + colores + logo) alimenta un paso manual en Claude Design.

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
    <div className="mx-auto max-w-4xl px-6 py-8 sm:px-8">
      {tenant && (
        <Link href="/superadmin" className="mb-4 inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground">
          <ArrowLeft className="h-3.5 w-3.5" /> Tenants
        </Link>
      )}
      <div className="mb-2 flex items-center gap-3">
        <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-primary/10 text-primary">
          <QrCode className="h-5 w-5" />
        </div>
        <h1 className="font-display text-2xl font-semibold tracking-tight text-foreground">QRs por sucursal</h1>
      </div>
      <p className="mb-6 text-sm text-muted-foreground">
        Descarga el SVG y pásalo a Claude Design para componer el cartel. El logo y los
        colores vienen de M5; si aún no existen, se llenan a mano.
      </p>
      {tenant && (
        <p className="mb-4 text-sm">
          Mostrando solo <b>{tenant}</b> —{" "}
          <Link href="/superadmin/qr" className="text-primary hover:underline">
            ver todas →
          </Link>
        </p>
      )}
      {error && (
        <Alert variant="destructive" className="mb-6">
          <AlertDescription className="font-mono text-xs">{error}</AlertDescription>
        </Alert>
      )}
      <div className="flex flex-col gap-4">
        {stores.map((s) => (
          <QrCard key={s.id} store={s} />
        ))}
      </div>
      {stores.length === 0 && !error && <p className="text-sm text-muted-foreground">Sin sucursales todavía.</p>}
    </div>
  );
}
