# altavision — dashboard (Vercel)

Next.js (App Router, TS). M0: solo login + `/admin` mostrando `/api/me`. Pantallas
de producto desde M1.

## Correr en local

```bash
npm install                 # necesita Node 20+ para @auth0/nextjs-auth0 v4;
                            # este package.json pinea v3 + Next 14 para Node 18
cp .env.local.example .env.local
npm run dev                 # http://localhost:3000  -> redirige a /admin
```

El backend tiene que estar arriba (`cd ../hardware && uvicorn server:app --reload`,
puerto 8000) con `DEV_AUTH_BYPASS` en su `.env`.

## Estado

- **Auth0: stub.** `middleware.ts` deja pasar y `lib/api.ts` manda `X-Dev-Email`
  mientras `AUTH0_ISSUER_BASE_URL` no esté seteada. El backend acepta ese header
  por `DEV_AUTH_BYPASS`.
- **Sin verificar aún**: `npm install` + `npm run dev` no se corrieron (Node 18 en
  la máquina de desarrollo). Revisar versiones al primer install.

## Cuando exista el tenant Auth0

1. Crear en Auth0: una **API** (`https://api.altavision.ai`, RS256) y una **Regular
   Web App** con callback `http://localhost:3000/api/auth/callback` (y el de Vercel).
2. Llenar las `AUTH0_*` en `.env.local` y borrar `DEV_AUTH_EMAIL`.
3. En el backend: llenar `AUTH0_DOMAIN` y borrar `DEV_AUTH_BYPASS`.
4. `middleware.ts` y `lib/api.ts` cambian de rama solos al ver `AUTH0_ISSUER_BASE_URL`.

> Nota: el plan asume el pathing v3 (`/api/auth/[auth0]`, callback `/api/auth/callback`).
> Si se sube a `@auth0/nextjs-auth0` v4 las rutas pasan a `/auth/*` y el callback a
> `/auth/callback` — ajustar Auth0 y este scaffold.
