import { Printer } from "lucide-react";
import { apiGet } from "@/lib/api";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Card, CardContent } from "@/components/ui/card";

// Vista de solo lectura: el QR y el cartel los sube el superadmin (ver
// /superadmin/qr) una vez que Claude Design los compone. Aquí el admin solo
// descarga para imprimir — por eso reusa GET /api/stores (ya trae las 3
// columnas, mismo endpoint de /admin/catalogo y /admin/marca) en vez de un
// endpoint propio.
type Store = {
  id: string;
  name: string;
  qr_asset_url: string | null;
  poster_asset_url: string | null;
};

export const dynamic = "force-dynamic";

function AssetLink({ url }: { url: string | null }) {
  return url ? (
    <a href={url} target="_blank" rel="noreferrer" className="text-primary hover:underline">
      descargar
    </a>
  ) : (
    <span className="text-muted-foreground">aún no disponible</span>
  );
}

export default async function ImpresosPage() {
  let stores: Store[] = [];
  let error = "";
  try {
    stores = await apiGet<Store[]>("/api/stores");
  } catch (e) {
    error = String(e);
  }

  return (
    <div className="mx-auto max-w-3xl px-6 py-8 sm:px-8">
      <div className="mb-2 flex items-center gap-3">
        <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-primary/10 text-primary">
          <Printer className="h-5 w-5" />
        </div>
        <h1 className="text-2xl font-semibold tracking-tight text-foreground">QR y cartel</h1>
      </div>
      <p className="mb-6 text-sm text-muted-foreground">
        Material listo para imprimir, por sucursal. Lo sube altavision — aquí solo se descarga.
      </p>
      {error && (
        <Alert variant="destructive" className="mb-6">
          <AlertDescription className="font-mono text-xs">{error}</AlertDescription>
        </Alert>
      )}
      <div className="flex flex-col gap-4">
        {stores.map((s) => (
          <Card key={s.id}>
            <CardContent className="p-4">
              <b className="text-foreground">{s.name}</b>
              <ul className="mt-2 flex flex-col gap-1 text-sm">
                <li>
                  QR: <AssetLink url={s.qr_asset_url} />
                </li>
                <li>
                  Cartel: <AssetLink url={s.poster_asset_url} />
                </li>
              </ul>
            </CardContent>
          </Card>
        ))}
      </div>
      {stores.length === 0 && !error && (
        <p className="text-sm text-muted-foreground">Sin sucursales todavía.</p>
      )}
    </div>
  );
}
