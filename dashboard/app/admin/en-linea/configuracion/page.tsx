import { Settings2 } from "lucide-react";
import { apiGet } from "@/lib/api";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { ChatBranding } from "./chat-branding";
import { OnlineSettingsForm, type OnlineSettings } from "./form";

export const dynamic = "force-dynamic";

// M14 — configuración del asistente en línea (online_routes.py).
export default async function ConfigEnLineaPage() {
  let s: (OnlineSettings & { conversaciones: number; conv_limit: number | null }) | null = null;
  let error = "";
  try {
    s = await apiGet("/api/online/settings");
  } catch (e) {
    error = /"detail":"([^"]*)"/.exec(String(e))?.[1] ?? String(e);
  }

  return (
    <div className="mx-auto max-w-3xl px-6 py-8 sm:px-8">
      <div className="mb-2 flex items-center gap-3">
        <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-primary/10 text-primary">
          <Settings2 className="h-5 w-5" />
        </div>
        <h1 className="font-display text-2xl font-semibold tracking-tight text-foreground">Asistente en línea</h1>
      </div>
      {error && (
        <Alert variant="destructive" className="mt-4">
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}
      {s && (
        <>
          <p className="mb-6 text-sm text-muted-foreground">
            Tus clientes lo abren en{" "}
            <a href={`https://${s.slug}.altavision.ai`} target="_blank" rel="noopener" className="font-mono text-primary hover:underline">
              {s.slug}.altavision.ai
            </a>{" "}
            · {s.conversaciones} conversaciones este mes{s.conv_limit ? ` de ${s.conv_limit}` : ""}
          </p>
          <ChatBranding />
          <OnlineSettingsForm s={s} />
        </>
      )}
    </div>
  );
}
