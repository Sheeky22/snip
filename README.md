# Snip URL Shortener

Snip is a multi-tenant URL shortener with company workspaces. Password sign-in requires an email verification code after password verification; Google sign-in remains unchanged. Admins can invite teammates. Workspace members and coordinators can create short links; links support expiry, trash and restore, QR codes stored in S3-compatible MinIO, temporary sharing, and click counts. Redirect click events are published to RabbitMQ and written to PostgreSQL by a background worker. Trashed links are erased after 30 days by a second worker. The frontend is React, TypeScript, Vite, and Tailwind CSS. The API is FastAPI with PostgreSQL and SQLModel.

## Requirements

- Python 3.10 or newer
- [uv](https://docs.astral.sh/uv/) for backend dependencies
- Node.js and npm
- PostgreSQL
- MinIO for QR code storage
- RabbitMQ for background jobs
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

Start the local RabbitMQ broker from the repository root:

```sh
docker compose up -d rabbitmq
```

RabbitMQ’s AMQP port is `5672`; its management console is at `http://localhost:15672` (`snip` / `snipdev`).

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
RABBITMQ_URL=amqp://snip:snipdev@localhost:5672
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

Run the click writer in a separate terminal from `backend/`:

```sh
uv run python -m workers.click_writer
```

It consumes `clicks.write`, inserts click rows in batches of up to 200, and retries failed batches before moving events to `clicks.write.dlq`. Queue progress is printed in the worker terminal.

Run the trash eraser in another terminal from `backend/`:

```sh
uv run python -m workers.trash_eraser
```

It consumes delayed `trash.erase` messages, permanently removes links still in Trash after 30 days, and skips links that have been restored or trashed again. Its queue progress is printed in the worker terminal.

Run the report worker in another terminal from `backend/`:

```sh
uv run python -m workers.report_worker
```

Reports are requested with `POST /reports` and return a job ID with `202`. The worker builds CSV or PDF click reports, stores them in MinIO, and updates progress/status for frontend polling at `GET /reports/{id}`. Downloads are available for seven days. Build failures retry after 30 seconds, 2 minutes, and 10 minutes before going to `reports.build.dlq` and marking the report failed.

Run the email worker in another terminal from `backend/`:

```sh
uv run python -m workers.email_worker
```

OTP, magic-link, and notification emails are published to RabbitMQ and sent through the existing SMTP service by this worker. Failed sends retry after 10 seconds, 1 minute, and 10 minutes, then move to `email.send.dlq`. Queue progress is printed in the worker terminal.

Run the in-app notification worker in another terminal from `backend/`:

```sh
uv run python -m workers.notification_worker
```

Application events are published once to the `snip.events` topic exchange. The email worker and notification worker consume separate queues bound to the event types they handle, so either listener can retry independently. In-app notifications are stored in PostgreSQL and appear on the Notifications page; notification delivery preferences are stored in `notification_prefs`. The worker retries failed database writes three times before moving them to `notify.inapp.dlq`.

The Notifications page includes report-ready, link-share, share-expiry, per-link traffic-limit, link-change, and member-disable events. Traffic-limit alerts fire when a link reaches the creator-configured clicks-per-minute limit and are deduplicated to at most one alert per link per minute.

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
