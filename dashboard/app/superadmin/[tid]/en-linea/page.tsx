import Link from "next/link";
import { apiGet } from "@/lib/api";
import { RdError, RdField, RdHeader, RdPage, RdSection, rdBtn, rdBtnSecondary, rdInput } from "@/components/rd";
import { RdBack } from "@/components/rd-back";
import { updateOnline, updateSinPrecios } from "../../actions";

export const dynamic = "force-dynamic";

// M14 — el asistente en línea de un tenant, visto por el superadmin: activarlo/apagarlo y su
// límite de conversaciones (solo superadmin, PUT /api/admin/tenants/{tid}/online). Rediseño
// 2026-10: su configuración (catálogo, entregas, contacto) se edita en Tiendas y en línea,
// pestaña «Chat en línea», igual que en el panel del admin.
type Tenant = {
  id: string;
  name: string;
  slug: string;
  online_enabled: boolean;
  online_conv_limit: number | null;
  sin_precios: boolean;
  online: { conversaciones: number } | null;
};

export default async function TenantEnLinea({ params }: { params: { tid: string } }) {
  const { tid } = params;
  let tenant: Tenant | null = null;
  let error = "";
  try {
    tenant = await apiGet<Tenant>(`/api/admin/tenants/${tid}`);
  } catch (e) {
    error = String(e);
  }

  const changeOnline = updateOnline.bind(null, tid);
  const changeSinPrecios = updateSinPrecios.bind(null, tid);

  return (
    <RdPage>
      <RdHeader
        back={<RdBack href={`/superadmin/${tid}`}>{tenant?.name ?? "Tenant"}</RdBack>}
        title={`Asistente en línea${tenant ? ` — ${tenant.name}` : ""}`}
        desc="Producto aparte, independiente del plan. Al llegar al límite del mes el chat en línea se corta («Servicio no disponible»)."
      />
      {error && <RdError>{error}</RdError>}

      {tenant && (
        <RdSection n={1} title="Servicio" desc="Prenderlo o apagarlo y cuántas conversaciones al mes puede tener.">
          <div className="flex flex-wrap items-center gap-3 text-sm text-rd-sub">
            <span
              className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${tenant.online_enabled ? "bg-rd-green/15 text-rd-green" : "bg-rd-seg text-rd-sub"}`}
            >
              {tenant.online_enabled ? "Activo" : "Apagado"}
            </span>
            <span>
              Vive en <span className="font-rdmono text-rd-ink">{tenant.slug}.altavision.ai</span>
              {tenant.online && tenant.online_enabled && (
                <>
                  {" "}· {tenant.online.conversaciones} conversaciones este mes
                  {tenant.online_conv_limit ? ` de ${tenant.online_conv_limit}` : " (sin límite)"}
                </>
              )}
            </span>
          </div>
          <form action={changeOnline} className="flex flex-wrap items-end gap-3">
            <input type="hidden" name="enabled" value={tenant.online_enabled ? "true" : "false"} />
            <div className="min-w-[220px] flex-1">
              <RdField label="Límite de conversaciones al mes" optional="vacío = sin límite" htmlFor="conv-limit">
                <input id="conv-limit" type="number" name="conv_limit" min={1} max={1000000} defaultValue={tenant.online_conv_limit ?? ""} className={rdInput} />
              </RdField>
            </div>
            <button type="submit" className={rdBtnSecondary}>Guardar límite</button>
          </form>
          <form action={changeOnline} className="flex justify-end">
            <input type="hidden" name="enabled" value={tenant.online_enabled ? "false" : "true"} />
            <input type="hidden" name="conv_limit" value={tenant.online_conv_limit ?? ""} />
            <button
              type="submit"
              className={tenant.online_enabled ? `${rdBtn} bg-destructive hover:bg-destructive/90` : rdBtn}
            >
              {tenant.online_enabled ? "Apagar asistente en línea" : "Activar asistente en línea"}
            </button>
          </form>
        </RdSection>
      )}

      {tenant && (
        <RdSection
          n={2}
          title="Pedidos sin precio"
          desc="El chat de sus sucursales y el en línea dejan de enseñar precios, cupones y pago con tarjeta. Los pedidos en línea los confirma un vendedor por teléfono, y si no se confirman, el panel se lo recuerda."
        >
          <form action={changeSinPrecios} className="flex flex-wrap items-center justify-between gap-3">
            <input type="hidden" name="enabled" value={tenant.sin_precios ? "false" : "true"} />
            <span className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${tenant.sin_precios ? "bg-rd-green/15 text-rd-green" : "bg-rd-seg text-rd-sub"}`}>
              {tenant.sin_precios ? "Prendido" : "Apagado"}
            </span>
            <button type="submit" className={tenant.sin_precios ? rdBtnSecondary : rdBtn}>
              {tenant.sin_precios ? "Volver a enseñar precios" : "Prender pedidos sin precio"}
            </button>
          </form>
        </RdSection>
      )}

      {tenant && (
        <p className="m-0 text-sm text-rd-sub">
          {tenant.online_enabled ? (
            <>
              Catálogo, entregas y contacto se configuran en{" "}
              <Link href={`/superadmin/${tid}/tiendas`} className="font-semibold text-rd-navy underline hover:text-rd-green">
                Tiendas y en línea
              </Link>
              , pestaña «Chat en línea».
            </>
          ) : (
            "Actívalo para configurar catálogo, recogida y envíos."
          )}
        </p>
      )}
    </RdPage>
  );
}
