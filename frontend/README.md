# Bygone frontend (Vue 3 + TypeScript + Vite)

This replaces the single-file `static/app.js` client with a component tree. It is
built **into `static/dist/`** and served by the existing FastAPI mount, so the
backend needs no changes and the legacy client at `/` keeps working.

## Run it

The build output is opened through the backend, which also serves `/api`:

```
http://127.0.0.1:8000/static/dist/index.html
```

Development (hot reload, proxies `/api` and `/static` to `127.0.0.1:8000`):

```
cd frontend
pnpm install
pnpm dev          # http://127.0.0.1:5173
```

Build and preview:

```
cd frontend
pnpm build        # writes ../static/dist
pnpm preview      # http://127.0.0.1:4173, proxies /api
pnpm typecheck    # vue-tsc --noEmit
```

`base` is `/static/dist/` and `vite.config.ts` points the proxy at
`http://127.0.0.1:8000`; change the `backend` constant there if the API moves.

## Layout

| Path | Role |
| --- | --- |
| `src/lib/api.ts` | typed wrappers for every endpoint the legacy client used |
| `src/lib/store.ts` | reactive state plus `bootstrap()` / `loadAll()` |
| `src/lib/bus.ts` | the three cross-component channels (editor, memory, search jump) |
| `src/lib/starfield.ts` | the starry-sky canvas, ported verbatim from `static/app.js` |
| `src/components/SkyStage.vue` | canvas host, memory sheet, line menu, line editor |
| `src/components/EditorDrawer.vue` | drawer shell; panels below it |
| `src/components/*Panel.vue` | profile, events, milestones, persons, friends, shares, admin, media |
| `src/components/TimelineList.vue` / `MapView.vue` | media timeline and Leaflet map |

`static/style.css` is still the single stylesheet — it is linked from
`frontend/index.html` at runtime, not bundled, so colours and classes stay in one
place. Leaflet is now bundled from npm instead of the unpkg CDN.

## Parity notes

- The canvas module keeps the legacy drawing code and constants unchanged; the
  only dropped code is the dead `renderStarDetail` (`#starDetail` does not exist
  in the markup).
- Timeline markup is real templates instead of `innerHTML` strings, so text is
  escaped by Vue. The map popup/`divIcon` HTML is escaped explicitly.
- The legacy admin role-toggle handler threw a `ReferenceError` (status element
  read before assignment); the Vue version shows `角色已更新。` as intended.
- `static/app.js` and `static/index.html` are untouched; delete them only after
  the new client is accepted.
