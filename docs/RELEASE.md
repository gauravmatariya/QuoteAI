# QuoteAI release guide

## Two ways to run the application

**Sample calculation.** Open `/estimate` to compare SS 304 and SS 316 against a fictional M8 bolt enquiry. The FastAPI pricing engine resolves the catalogue price and pack size. The PDF and Excel downloads use the same server calculation. No customer or workspace data is read or saved in this mode.

**Workspace.** The full enquiry, approval and issue workflow needs MongoDB. Start a local replica set first. Use `.env.example` to configure local development. Keep real credentials out of Git. Use a separate database and local storage directory for development.

Run from a Windows checkout with the Python environment and frontend dependencies installed.

```powershell
npm.cmd --prefix frontend run build
$env:APP_BASE_URL="http://127.0.0.1:8010"
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8010 --no-access-log
```

Open http://127.0.0.1:8010. In development the sign-up screen provides a local verification link. The development outbox contains tokens. Keep the server bound to localhost. Use localhost only for fictional test records.

## Production checklist

- Set `APP_ENV=production`, a matching HTTPS `APP_BASE_URL`, secure cookies and unique JWT and CSRF secrets.
- Supply a restricted MongoDB Atlas URI as `MONGODB_URI` and the intended database name in `MONGODB_DB_NAME`. Grant only the application database permissions and allow only trusted outbound addresses in Atlas. Keep public access blocked.
- Set `RESEND_API_KEY` and a verified sender in `EMAIL_FROM`. Confirm delivery with a controlled mailbox. Check verification, password recovery and invitations.
- Keep production files in a private Vercel Blob store. Check customer documents, team roles, approval limits and audit history before accepting real orders.
- Redeploy the same Git version after configuration. Check `/api/v1/availability` and `/api/v1/ready`. Both workspace and registration should be enabled and the database should report connected. Confirm email delivery separately.
- When workspace services are unavailable, the site offers sample pricing. A working estimate does not verify the full production workflow.

## Regression checks

Use a disposable MongoDB replica set on port 27017. The Python tests reset their own test databases. The browser script creates fictional local accounts. Never target it at production.

```powershell
.\.venv\Scripts\python.exe -m pytest backend/tests -q
npm.cmd --prefix frontend test
$env:QUOTEAI_BROWSER_CHANNEL="chrome"
node frontend/e2e/run_e2e.mjs
```
