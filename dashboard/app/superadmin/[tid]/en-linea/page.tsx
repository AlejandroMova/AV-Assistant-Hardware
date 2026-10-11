import Link from "next/link";
import { ArrowLeft, Globe } from "lucide-react";
import { apiGet } from "@/lib/api";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { ChatBranding } from "@/app/admin/en-linea/configuracion/chat-branding";
import { OnlineSettingsForm, type OnlineSettings } from "@/app/admin/en-linea/configuracion/form";
import { updateOnline } from "../../actions";

export const dynamic = "force-dynamic";

// M14 — el asistente en línea de un tenant, visto por el superadmin: activarlo/apagarlo y su
// límite de conversaciones (solo superadmin, PUT /api/admin/tenants/{tid}/online) y, prendido,
// la misma configuración que edita el admin en /admin/en-linea/configuracion (con ?tenant_id=).
type Tenant = {
  id: string;
  name: string;
  slug: string;
  online_enabled: boolean;
  online_conv_limit: number | null;
  online: { conversaciones: number } | null;
};

const inputClass =
  "h-9 rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-sm focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring";

export default async function TenantEnLinea({ params }: { params: { tid: string } }) {
  const { tid } = params;
  let tenant: Tenant | null = null;
  let settings: OnlineSettings | null = null;
  let error = "";
  try {
    tenant = await apiGet<Tenant>(`/api/admin/tenants/${tid}`);
    if (tenant.online_enabled) settings = await apiGet<OnlineSettings>(`/api/online/settings?tenant_id=${tid}`);
  } catch (e) {
    error = String(e);
  }

  const changeOnline = updateOnline.bind(null, tid);

  return (
    <div className="mx-auto max-w-3xl px-6 py-8 sm:px-8">
      <Link href={`/superadmin/${tid}`} className="mb-4 inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground">
        <ArrowLeft className="h-3.5 w-3.5" /> {tenant?.name ?? "Tenant"}
      </Link>
      <div className="mb-6 flex items-center gap-3">
        <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-primary/10 text-primary">
          <Globe className="h-5 w-5" />
        </div>
        <h1 className="font-display text-2xl font-semibold tracking-tight text-foreground">
          Asistente en línea{tenant ? ` — ${tenant.name}` : ""}
        </h1>
      </div>

      {error && (
        <Alert variant="destructive" className="mb-6">
          <AlertDescription className="font-mono text-xs">{error}</AlertDescription>
        </Alert>
      )}

      {tenant && (
        // Producto aparte, independiente del plan. Al llegar al límite del mes el chat en
        // línea se corta ("Servicio no disponible").
        <Card className="mb-6">
          <CardHeader className="pb-3">
            <CardTitle className="flex items-center gap-2 text-base">
              Servicio
              {tenant.online_enabled ? <Badge variant="success">Activo</Badge> : <Badge variant="secondary">Apagado</Badge>}
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-3 text-sm">
            <p className="text-muted-foreground">
              Vive en <span className="font-mono text-foreground">{tenant.slug}.altavision.ai</span>
              {tenant.online && tenant.online_enabled && (
                <>
                  {" "}· {tenant.online.conversaciones} conversaciones este mes
                  {tenant.online_conv_limit ? ` de ${tenant.online_conv_limit}` : " (sin límite)"}
                </>
              )}
            </p>
            <form action={changeOnline} className="flex flex-wrap items-end gap-3">
              <input type="hidden" name="enabled" value={tenant.online_enabled ? "true" : "false"} />
              <label className="flex flex-col gap-1">
                Límite de conversaciones al mes (vacío = sin límite)
                <input
                  type="number" name="conv_limit" min={1} max={1000000}
                  defaultValue={tenant.online_conv_limit ?? ""}
                  className={inputClass}
                />
              </label>
              <Button type="submit" size="sm" variant="outline">Guardar límite</Button>
            </form>
            <form action={changeOnline}>
              <input type="hidden" name="enabled" value={tenant.online_enabled ? "false" : "true"} />
              <input type="hidden" name="conv_limit" value={tenant.online_conv_limit ?? ""} />
              <Button type="submit" size="sm" variant={tenant.online_enabled ? "destructive" : "default"}>
                {tenant.online_enabled ? "Apagar asistente en línea" : "Activar asistente en línea"}
              </Button>
            </form>
          </CardContent>
        </Card>
      )}

      {tenant && !tenant.online_enabled && (
        <p className="text-sm text-muted-foreground">Actívalo para configurar catálogo, recogida y envíos.</p>
      )}
      {settings && <ChatBranding tenantId={tid} />}
      {settings && <OnlineSettingsForm s={settings} tenantId={tid} />}
    </div>
  );
}
