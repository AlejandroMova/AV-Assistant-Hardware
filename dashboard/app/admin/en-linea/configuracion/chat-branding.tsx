import { apiGet } from "@/lib/api";
import { BrandingForm } from "@/app/admin/marca/branding-form";
import type { Branding } from "@/app/admin/marca/actions";

// Colores, logo y slogan en la configuración del en línea, con la vista previa de SU chat.
// Son los mismos del tenant que se editan en Marca (uno para sucursales y en línea): aquí se
// reusa BrandingForm tal cual. tenantId: solo el superadmin.
export async function ChatBranding({ tenantId }: { tenantId?: string }) {
  let branding: (Branding & { stores: { kind: string; qr_token: string }[] }) | null = null;
  try {
    branding = await apiGet(`/api/branding${tenantId ? `?tenant_id=${tenantId}` : ""}`);
  } catch {
    return null; // la configuración de abajo sigue funcionando sin esta sección
  }
  if (!branding) return null;
  return (
    <section className="mb-8">
      <h2 className="font-display text-lg font-semibold text-foreground">Chat</h2>
      <p className="mb-4 text-sm text-muted-foreground">
        Los colores, el logo y el slogan son los mismos para tus sucursales y el en línea: cambiarlos aquí es lo mismo
        que cambiarlos en Marca.
      </p>
      <BrandingForm
        initial={branding}
        qrToken={branding.stores.find((s) => s.kind === "online")?.qr_token ?? null}
        tenantId={tenantId}
      />
    </section>
  );
}
