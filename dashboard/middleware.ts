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

export default function middleware(req: NextRequest, ev: NextFetchEvent) {
  if (req.nextUrl.pathname === "/") {
    // chat.html lee el slug del mismo hostname y pide /public/config?slug=.
    if (tenantSlug(req.headers.get("host") ?? "")) return NextResponse.rewrite(new URL("/chat.html", req.url));
    return NextResponse.next(); // el panel: app/page.tsx decide login o dashboard
  }
  return auth ? auth(req, ev) : NextResponse.next();
}

export const config = {
  matcher: ["/", "/admin/:path*", "/superadmin/:path*", "/ordenes/:path*", "/quotes/:path*"],
};
