import type { NextRequest } from "next/server";
import { withMiddlewareAuthRequired } from "@auth0/nextjs-auth0/edge";

// Sin tenant Auth0 todavía (M0 con stub): el middleware deja pasar y la identidad
// la resuelve el backend por DEV_AUTH_BYPASS. Cuando AUTH0_ISSUER_BASE_URL exista,
// withMiddlewareAuthRequired protege /admin y /superadmin de verdad.
const auth0Configured = Boolean(process.env.AUTH0_ISSUER_BASE_URL);

export default auth0Configured
  ? withMiddlewareAuthRequired()
  : function passthrough(_req: NextRequest) {};

export const config = {
  matcher: ["/admin/:path*", "/superadmin/:path*", "/ordenes/:path*", "/quotes/:path*"],
};
