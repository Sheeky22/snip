import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from routes import healthRoute, authRoute, inviteRoute, oauthRoute, workspaceRoute, linkRoute



app = FastAPI(title="Snip")

frontend_origin = os.environ.get("FRONTEND_URL", "http://localhost:5173").rstrip("/")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[frontend_origin],
    allow_origin_regex=r"https?://(localhost|127\.0\.0\.1)(:\d+)?",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(healthRoute.router)
app.include_router(authRoute.router)
app.include_router(inviteRoute.router)
app.include_router(oauthRoute.router)
app.include_router(workspaceRoute.router)
app.include_router(linkRoute.router)
























