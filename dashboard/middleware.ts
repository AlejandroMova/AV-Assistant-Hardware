import { NextResponse, type NextFetchEvent, type NextRequest } from "next/server";
import { withMiddlewareAuthRequired } from "@auth0/nextjs-auth0/edge";

// Sin tenant Auth0 todavía (M0 con stub): el middleware deja pasar y la identidad
// la resuelve el backend por DEV_AUTH_BYPASS. Cuando AUTH0_ISSUER_BASE_URL exista,
// withMiddlewareAuthRequired protege /admin y /superadmin de verdad.
const auth = process.env.AUTH0_ISSUER_BASE_URL ? withMiddlewareAuthRequired() : null;

// M14: <slug>.altavision.ai/ (la raíz, sin token) es el asistente en línea de ese tenant.
// El panel vive en app.altavision.ai; api y www tampoco son tenants. En local sirve
// <slug>.localhost:3000 (el navegador lo resuelve solo a 127.0.0.1).
const NO_SON_TENANT = new Set(["app", "api", "www"]);

function tenantSlug(host: string): string | null {
  const m = /^([a-z0-9-]+)\.(altavision\.ai|localhost)$/.exec(host.split(":")[0].toLowerCase());
  return m && !NO_SON_TENANT.has(m[1]) ? m[1] : null;
}

// M15: <slug>.altavision.ai/<campaña> también es el chat en línea (chat.html lee la campaña del
// path). Un segmento con forma de token de QR ([a-z2-7]{8}) lo sigue reescribiendo next.config a
// la sucursal, y las rutas del panel no son campañas (campaigns_routes.RESERVADOS no las acepta).
const CAMPANA = /^\/[a-z0-9-]+$/;
const TOKEN = /^\/[a-z2-7]{8}$/;
const PANEL = /^\/(admin|superadmin|ordenes|quotes)(\/|$)/;

export default function middleware(req: NextRequest, ev: NextFetchEvent) {
  const path = req.nextUrl.pathname;
  const enTenant = tenantSlug(req.headers.get("host") ?? "") !== null;
  if (path === "/" || (CAMPANA.test(path) && !TOKEN.test(path) && !PANEL.test(path))) {
    // chat.html lee el slug del mismo hostname y pide /public/config?slug=.
    if (enTenant) return NextResponse.rewrite(new URL("/chat.html", req.url));
    return NextResponse.next(); // el panel: app/page.tsx decide login o dashboard
  }
  return auth && PANEL.test(path) ? auth(req, ev) : NextResponse.next();
}

export const config = {
  // "/:campana" = un solo segmento (las campañas); los archivos con punto no son campaña.
  matcher: ["/", "/:campana([a-z0-9-]+)", "/admin/:path*", "/superadmin/:path*", "/ordenes/:path*", "/quotes/:path*"],
};
