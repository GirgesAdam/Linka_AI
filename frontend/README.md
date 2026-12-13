# Linka frontend

Next.js 16 App Router application for the Linka clinic platform.

## Local setup

1. Copy the frontend environment example to `.env.local`.
2. Configure the Supabase public URL and publishable/anon key for the approved development environment.
3. Set `TIA_API_URL=http://127.0.0.1:8000` when running the FastAPI backend locally.
4. Install the locked dependencies with `npm ci`.
5. Start the development server with `npm run dev`.
6. Open `http://localhost:3000`.

Use only the public Supabase key in browser configuration. Never place a service-role key, database password, model key or other server secret in frontend environment variables or committed files. Verify the target environment before testing; do not assume a local configuration points to Staging or Production.

## Security model

- Supabase is used for Auth/session management in the frontend.
- Business data is fetched from FastAPI, not the Supabase Data API.
- FastAPI receives the Supabase bearer token and the active workspace context.
- Workspace selection is stored in an HttpOnly cookie.
- Admin/member authorization is enforced by FastAPI; frontend visibility is not an authorization boundary.

## Main application areas

- `/dashboard` — operational summary
- `/inbox` — conversations and human handoff
- `/appointments` — appointment operations
- `/patients` — patient CRM
- `/automations` — automation rules and jobs
- `/channels` — communication channels
- `/team` — workspace team management

## Verification

From `frontend/`:

```bash
npm run lint
npm run typecheck
npm run build
```

For the current Agent V3 status and rollout restrictions, see [the V3 status](../docs/agent-v3/STATUS.md). V3 is not active for customer traffic; the V2 runtime remains frozen.
