# Text-to-SQL Generator

The app connects to PostgreSQL, sends relevant schema metadata and a question to Groq, and displays the validated SQL and the result rows.

## Run locally

1. Run `docker compose up -d db` for the optional demo database. Fresh volumes receive sample tables and a read-only role. Existing volumes are preserved and continue to use their existing roles and data.
2. Copy `backend/.env.example` to `backend/.env` if you do not have one. Set `GROQ_API_KEY` and point `READONLY_DATABASE_URL` at your demo or existing read-only role. You can leave the URL blank and connect through the UI.
3. From `backend`, run `python3 -m venv venv`, `venv/bin/python -m pip install -r requirements.txt`, and `venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port 8000`.
4. From `frontend`, run `npm ci` and `npm run dev`. Open http://localhost:3000. Set `NEXT_PUBLIC_API_URL` in `frontend/.env.local` if the API uses a different address.

## Connect your own database

In **Connect your PostgreSQL database**, enter the host, port, database, schema, and a role with SELECT access only to the tables or columns you intend to make queryable. Select **Connect database** and ask a question. The schema panel and future queries use the active connection. **Disconnect** clears the session and switches back to the default database.

The backend accepts only PostgreSQL hosts and ports listed in its `APP_DATABASE_TARGETS` setting. Add a trusted remote target in `host:port` format and restart the backend. Remote database connections verify the endpoint certificate using the system trust store. For a database on another local port, add that local target too. Network reachability is from the backend machine.

Connection credentials and session tokens live in memory. Connections expire after an hour of inactivity or when the single backend process restarts. History is held in the browser tab for the current connection. For non-loopback use, configure HTTPS, a long random `APP_ACCESS_TOKEN`, and the exact trusted `CORS_ORIGINS`. Enter the token in the UI. For separate data access, use named profiles that point to different restricted PostgreSQL roles. Omit the shared app token if everyone should use an individual token. For example:

```dotenv
APP_ACCESS_PROFILES='{"analyst":{"token":"replace-with-a-long-random-token","readonly_database_url":"postgresql://analyst:password@localhost:5432/demo","database_targets":[]}}'
```

Each profile can use its own default role, and its custom database sessions are scoped to that profile. An empty `database_targets` list disables custom connections for that profile.

Questions and selected schema metadata are sent to Groq. Sample data is off by default. You can opt in when connecting a database or set `INCLUDE_SAMPLE_ROWS=true` for the default connection. Only limited numeric, date, and boolean values are eligible. Use PostgreSQL column grants for access control and configure `DENIED_COLUMNS` as an additional restriction.

## Deploy

Set `NEXT_PUBLIC_API_URL` on the Next.js host to the public HTTPS URL of the FastAPI backend. Set `CORS_ORIGINS` on the backend to the frontend’s exact origin, and configure an app access token or individual access profiles. The existing stack uses Vercel for Next.js, Render for FastAPI, and Neon for PostgreSQL. The deployment needs its own Groq key, database roles, and allowed connection targets.

The SQL validator checks syntax, scope, and allowed operations. Compare generated answers with the intended business definitions when accuracy matters.

## Verify

From `backend`, run `venv/bin/python -m pytest`. The tests use a deterministic model fixture and do not call Groq. From `frontend`, run `npm run lint` and `npm run build`.
