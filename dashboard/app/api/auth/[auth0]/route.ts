import { handleAuth } from "@auth0/nextjs-auth0";

// Monta /api/auth/login, /api/auth/logout, /api/auth/callback, /api/auth/me.
// Inerte hasta que las AUTH0_* estén en el entorno.
export const GET = handleAuth();
