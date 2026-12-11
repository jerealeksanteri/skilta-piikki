# SkiltaPiikki frontend

The Telegram Mini App UI: React 19, TypeScript and Vite, served by nginx in production.

Run it with the rest of the stack from the repository root (`docker compose up --build`), or on its own against a backend on port 8000:

```bash
npm ci
npm run dev      # http://localhost:5173, proxies /api to API_PROXY_TARGET (default http://localhost:8000)
npm run lint
npm run build    # tsc -b && vite build
```

See [docs/Frontend.md](../docs/Frontend.md) (also in the [wiki](https://github.com/jerealeksanteri/skilta-piikki/wiki/Frontend)) for the architecture, routes, API client, UI kit and conventions.
