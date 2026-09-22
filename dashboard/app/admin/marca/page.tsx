import { Palette } from "lucide-react";
import { MarcaView } from "./view";

export const dynamic = "force-dynamic";

// M5 — nivel admin (por tenant). Los 4 campos brand_* de `tenants` + un preview en
// vivo del chat (iframe de /{qr_token}, reusa applyBrand() de chat.html sin tocarlo).
// La vista en sí vive en ./view.tsx (M9 post-M10): la reusa /superadmin/[tid]/marca.

export default function MarcaPage() {
  return (
    <div className="mx-auto max-w-5xl px-6 py-8 sm:px-8">
      <div className="mb-6 flex items-center gap-3">
        <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-primary/10 text-primary">
          <Palette className="h-5 w-5" />
        </div>
        <h1 className="font-display text-2xl font-semibold tracking-tight text-foreground">Marca</h1>
      </div>
      <MarcaView />
    </div>
  );
}
