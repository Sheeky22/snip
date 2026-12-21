# Snip URL Shortener

Snip is a multi-tenant URL shortener with company workspaces. Users can sign in with a password or Google, and admins can invite teammates. Workspace members and coordinators can create short links; links support expiry, revocation, QR codes stored in S3-compatible MinIO, temporary sharing, and click counts. The frontend is React, TypeScript, Vite, and Tailwind CSS. The API is FastAPI with PostgreSQL and SQLModel.

## Requirements

- Python 3.10 or newer
- [uv](https://docs.astral.sh/uv/) for backend dependencies
- Node.js and npm
- PostgreSQL
- MinIO for QR code storage
- A local SMTP catcher such as Mailpit or MailHog for OTP and invite emails
- Google OAuth credentials if using Google sign-in

## Configure services

Create a PostgreSQL database named `urlshortner` (or use another name and update the connection URL). Start MinIO with the project’s local defaults:

```sh
docker run -p 9000:9000 -p 9001:9001 \
  --name minio \
  -e MINIO_ROOT_USER=minioadmin \
  -e MINIO_ROOT_PASSWORD=minioadmin123 \
  -v minio_data:/data \
  pgsty/silo:latest server /data \
  --console-address ":9001"
```

MinIO’s API is at `http://localhost:9000` and its console is at `http://localhost:9001`. The backend expects an SMTP server at `localhost:1025` for OTP and magic-link email delivery.

## Run the backend

From the repository root, create `backend/.env` with the required settings:

```dotenv
DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5432/urlshortner
SECRET_KEY=replace-with-a-long-random-secret
BASE_URL=http://localhost:8000
FRONTEND_URL=http://localhost:5173

# Required by Google sign-in; use your Google OAuth client credentials.
GOOGLE_CLIENT_ID=your-client-id
GOOGLE_CLIENT_SECRET=your-client-secret

# Optional overrides; these match the local MinIO command above.
MINIO_ENDPOINT=http://localhost:9000
MINIO_ACCESS_KEY=minioadmin
MINIO_SECRET_KEY=minioadmin123
MINIO_BUCKET=snip-qr-codes
MINIO_REGION=us-east-1
CLICK_IP_HASH_SECRET=replace-with-another-random-secret
```

Register `http://localhost:8000/oauth/google/callback` as an authorized Google OAuth redirect URI. `SECRET_KEY` is also used for OTP hashing if `OTP_PEPPER` is not set.

Install dependencies, apply database migrations, and start FastAPI:

```sh
cd backend
uv sync
uv run alembic upgrade head
uv run uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

The API is available at `http://localhost:8000`; interactive API documentation is at `http://localhost:8000/docs`.

## Run the frontend

In another terminal:

```sh
cd frontend
npm install
```

Create `frontend/.env.local`:

```dotenv
VITE_API_BASE_URL=http://localhost:8000
```

Start the Vite development server:

```sh
npm run dev
```

Open the URL Vite prints (normally `http://localhost:5173`). To create a production build, run `npm run build` from `frontend/`.

## Main API areas

- Authentication and OTP: `/auth`
- Google OIDC: `/oauth`
- Company invitations and magic-link password reset: `/invite`
- Admin member management: `/members`
- Workspaces: `/workspace`
- Links, QR codes, sharing, and redirects: `/links` and `/r/{short_code}`
- Health checks: `/health/api` and `/health/db`
