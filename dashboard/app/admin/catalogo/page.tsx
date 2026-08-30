import Link from "next/link";
import { apiGet } from "@/lib/api";
import { UploadForm } from "./upload-form";

export const dynamic = "force-dynamic";

// M3 — nivel admin. Una tarjeta por tienda: estado del catálogo + subir CSV.
// El CSV no se guarda: se parsea a filas de catalog_items y se tira.
type Store = {
  id: string;
  name: string;
  location: string | null;
  tenant: string;
  catalog_source: "csv" | "api";
  catalog_updated_at: string | null;
  item_count: number;
};

function hace(iso: string | null): string {
  if (!iso) return "nunca";
  const dias = Math.floor((Date.now() - Date.parse(iso)) / 86_400_000);
  if (dias <= 0) return "hoy";
  if (dias === 1) return "hace 1 día";
  return `hace ${dias} días`;
}

export default async function CatalogoPage() {
  let stores: Store[] = [];
  let error = "";
  try {
    stores = await apiGet<Store[]>("/api/stores");
  } catch (e) {
    error = String(e);
  }

  return (
    <main style={{ padding: 24, fontFamily: "system-ui, sans-serif", maxWidth: 820 }}>
      <Link href="/admin">← Panel</Link>
      <h1>Catálogo</h1>
      {error && <pre style={{ color: "#c00" }}>{error}</pre>}
      {!error && stores.length === 0 && <p>No hay tiendas asignadas a tu cuenta.</p>}

      {stores.map((s) => (
        <section
          key={s.id}
          style={{ border: "1px solid #e3e6ef", borderRadius: 8, padding: 16, marginBottom: 20 }}
        >
          <h2 style={{ margin: "0 0 4px" }}>{s.name}</h2>
          <p style={{ color: "#666", margin: 0 }}>
            {s.tenant}
            {s.location ? ` · ${s.location}` : ""}
          </p>
          {s.catalog_source === "api" ? (
            <p style={{ marginTop: 8 }}>
              Origen: sincronización por API — <b>no configurado</b>.
            </p>
          ) : (
            <p style={{ marginTop: 8 }}>
              {s.item_count} productos · subido por CSV {hace(s.catalog_updated_at)}
            </p>
          )}
          <UploadForm storeId={s.id} />
        </section>
      ))}
    </main>
  );
}
