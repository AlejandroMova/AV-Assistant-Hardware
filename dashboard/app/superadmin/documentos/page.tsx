import { FileText } from "lucide-react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { listarDocumentos, type Documento } from "./actions";
import { DocumentosView } from "./view";

// M13 — biblioteca de fichas técnicas en PDF. Es global (una ficha de Retex sirve
// para cualquier tienda que venda Retex); qué tienda usa cuáles se escoge en
// /superadmin/[tid]/catalogo.
export const dynamic = "force-dynamic";

export default async function DocumentosPage() {
  let documentos: Documento[] = [];
  let error = "";
  try {
    documentos = await listarDocumentos();
  } catch (e) {
    error = String(e);
  }

  return (
    <div className="mx-auto max-w-4xl px-6 py-8 sm:px-8">
      <div className="mb-2 flex items-center gap-3">
        <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-primary/10 text-primary">
          <FileText className="h-5 w-5" />
        </div>
        <h1 className="font-display text-2xl font-semibold tracking-tight text-foreground">Fichas técnicas</h1>
      </div>
      <p className="mb-6 text-sm text-muted-foreground">
        PDFs de los fabricantes. El asistente los consulta para rendimientos y, cuando manda al cliente con un
        vendedor, le cita la guía con el link a la página. Revisa el texto de cada página antes de guardar: es lo
        que lee el asistente y contra lo que se verifican sus citas.
      </p>
      {error ? (
        <Alert variant="destructive">
          <AlertDescription className="font-mono text-xs">{error}</AlertDescription>
        </Alert>
      ) : (
        <DocumentosView documentos={documentos} />
      )}
    </div>
  );
}
