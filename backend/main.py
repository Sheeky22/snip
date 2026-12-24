import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from routes import healthRoute, authRoute, inviteRoute, oauthRoute, workspaceRoute, linkRoute, membersRoute, reportRoute, notificationRoute
from queueing.rabbitmq import close_publisher
from linkCache import warm_active_link_cache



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
app.include_router(membersRoute.router)
app.include_router(reportRoute.router)
app.include_router(notificationRoute.router)


@app.on_event("startup")
async def warm_redirect_link_cache():
    try:
        count = await warm_active_link_cache()
        print(f"[link-cache] warmed active links={count}", flush=True)
    except Exception as exc:
        print(f"[link-cache] startup warm failed: {type(exc).__name__}; cache will fill on demand", flush=True)


@app.on_event("shutdown")
async def shutdown_queue_publisher():
    await close_publisher()
























