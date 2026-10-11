import Link from "next/link";
import { apiGet } from "@/lib/api";
import { RdError, RdHeader, RdPage, rdBtn, rdBtnSecondary, rdCard } from "@/components/rd";
import { deleteCampaign, setCampaignActive, type Campaign } from "./actions";

export const dynamic = "force-dynamic";

const money = (n: number) =>
  "$" + Number(n).toLocaleString("es-MX", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

// "2026-10-31" -> "31/10/2026", sin pasar por Date (que lo leería en UTC y movería el día).
const day = (iso: string) => iso.split("-").reverse().join("/");

function descuento(c: NonNullable<Campaign["coupon"]>) {
  const cuanto = c.kind === "percent" ? `${Number(c.value)}%` : money(c.value) + (c.kind === "per_unit" ? " / pieza" : "");
  return c.skus ? `${cuanto} en ${c.skus.length} producto${c.skus.length === 1 ? "" : "s"}` : cuanto;
}

// M15 — campañas del asistente en línea: links con su mensaje, oferta, cupón y look propios.
// Rediseño 2026-10: la tabla queda igual; «Nueva campaña» pasa a su propia vista (./nueva).
export default async function CampanasPage() {
  let data: { slug: string; campaigns: Campaign[] } | null = null;
  let error = "";
  try {
    data = await apiGet<{ slug: string; campaigns: Campaign[] }>("/api/campaigns");
  } catch (e) {
    error = /"detail":"([^"]*)"/.exec(String(e))?.[1] ?? String(e);
  }
  const host = data ? `${data.slug}.altavision.ai` : "";
  const nueva = "/admin/en-linea/campanas/nueva";
  const th = "whitespace-nowrap px-6 py-3 text-left text-[13px] font-semibold text-rd-sub";
  const td = "px-6 py-4 align-top";

  return (
    <RdPage>
      <RdHeader
        title="Campañas"
        desc="Links que abren el chat hablando de una oferta: con tu mensaje, el cupón ya puesto y el asistente sabiendo de la oferta. Compártelos en redes, WhatsApp o un cartel."
        action={
          data && (
            <Link href={nueva} className={rdBtn}>
              + Nueva campaña
            </Link>
          )
        }
      />

      {error && <RdError>{error}</RdError>}

      {data && (
        <div className={`${rdCard} overflow-x-auto`}>
          <table className="w-full min-w-[900px] border-collapse text-[15px]">
            <thead>
              <tr className="border-b border-rd-div">
                <th className={th}>Campaña</th>
                <th className={th}>Cupón</th>
                <th className={th}>Vence</th>
                <th className={`${th} text-right`}>Conversaciones</th>
                <th className={`${th} text-right`}>Pedidos</th>
                <th className={`${th} text-right`}>Ventas</th>
                <th className={th}>Estado</th>
                <th className={th} />
              </tr>
            </thead>
            <tbody>
              {data.campaigns.map((c) => (
                <tr key={c.id} className="border-b border-rd-div last:border-b-0">
                  <td className={td}>
                    <Link href={`/admin/en-linea/campanas/${c.id}`} className="block font-semibold text-rd-ink hover:text-rd-green">
                      {c.name}
                    </Link>
                    <a
                      href={`https://${host}/${c.slug}`}
                      target="_blank"
                      rel="noopener"
                      className="block font-rdmono text-xs text-rd-navy hover:underline"
                    >
                      {host}/{c.slug}
                    </a>
                  </td>
                  <td className={td}>
                    {c.coupon ? (
                      <>
                        <span className="block font-rdmono text-xs font-semibold">{c.coupon.code}</span>
                        <span className="block text-xs text-rd-sub">
                          {descuento(c.coupon)} · {c.coupon.uses}
                          {c.coupon.max_uses != null && ` / ${c.coupon.max_uses}`} usos
                        </span>
                      </>
                    ) : (
                      "—"
                    )}
                  </td>
                  <td className={`${td} whitespace-nowrap`}>{c.expires_at ? day(c.expires_at) : "—"}</td>
                  <td className={`${td} text-right`}>{c.conversaciones}</td>
                  <td className={`${td} text-right`}>{c.pedidos}</td>
                  <td className={`${td} whitespace-nowrap text-right`}>{money(c.ventas)}</td>
                  <td className={td}>
                    <span
                      className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${c.active ? "bg-rd-green/15 text-rd-green" : "bg-rd-seg text-rd-sub"}`}
                    >
                      {c.active ? "Activa" : "Inactiva"}
                    </span>
                  </td>
                  <td className={td}>
                    <div className="flex justify-end gap-2">
                      <form action={setCampaignActive.bind(null, c, !c.active)}>
                        <button type="submit" className={`${rdBtnSecondary} !h-11 !px-3.5 text-sm`}>
                          {c.active ? "Desactivar" : "Activar"}
                        </button>
                      </form>
                      <form action={deleteCampaign.bind(null, c.id)}>
                        <button type="submit" className={`${rdBtnSecondary} !h-11 !px-3.5 text-sm`}>
                          Borrar
                        </button>
                      </form>
                    </div>
                  </td>
                </tr>
              ))}
              {data.campaigns.length === 0 && (
                <tr>
                  <td colSpan={8} className="px-6 py-12">
                    <div className="mx-auto flex max-w-sm flex-col items-center gap-2 text-center">
                      <span className="text-base font-bold">Aún no tienes campañas</span>
                      <span className="text-sm text-rd-sub">Crea la primera para medir cuántas conversaciones y ventas trae cada oferta.</span>
                      <Link href={nueva} className={`${rdBtnSecondary} mt-2`}>
                        Crear campaña
                      </Link>
                    </div>
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}
    </RdPage>
  );
}
