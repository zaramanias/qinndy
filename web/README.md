# DocAgent Web

Minimal React + Vite + TypeScript client, separate from Flutter and Streamlit.

```sh
npm install
cp .env.example .env.local
npm run dev
```

Set `VITE_API_BASE_URL` in `.env.local` (or the build environment). Development
falls back to `http://127.0.0.1:8000`; production API calls require an explicit URL.
Vite embeds this value at build time. Do not put secrets in `VITE_*` variables.

Design values live in `src/styles/tokens.css`; base styles and the responsive
1440px container live in `src/styles/globals.css`.

```sh
npm run build
npm run lint
```

The root flow uses POST /auth/login, GET /auth/me and POST /auth/logout. The Bearer token is stored under qinndy_access_token in localStorage; passwords are never persisted. Home expense data remains mock. Network/5xx failures preserve the token; restore 401 and logout 200/401 clear it.

Auth visual demo: open `/?auth-demo`. Home remains at `/`. All auth actions are local simulations; no API or storage is used.
