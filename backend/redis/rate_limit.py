import redis.asyncio as redis
from fastapi import Depends, FastAPI, HTTPException, Request

app = FastAPI()
r = redis.Redis(host="localhost", port=6379, decode_responses=True)
LIMIT, WINDOW = 5, 60

FIXED_WINDOW_LUA = """
local count = redis.call('INCR', KEYS[1])
local ttl   = redis.call('TTL',  KEYS[1])
if ttl < 0 then
  redis.call('EXPIRE', KEYS[1], ARGV[1])
  ttl = tonumber(ARGV[1])
end
return {count, ttl}
"""
fixed_window = r.register_script(FIXED_WINDOW_LUA)   # computes the SHA1, no network call yet


def reject(ttl: int):
    raise HTTPException(429, "Too many requests",
                        headers={"Retry-After": str(max(ttl, 1))})


async def rate_limit_naive(request: Request):        # step 1 version
    key = f"rl:naive:{request.client.host}"
    count = await r.incr(key)
    if count == 1:
        await r.expire(key, WINDOW)
    if count > LIMIT:
        reject(await r.ttl(key))


async def rate_limit_lua(request: Request):          # step 2 version
    key = f"rl:lua:{request.client.host}"
    count, ttl = await fixed_window(keys=[key], args=[WINDOW])
    if count > LIMIT:
        reject(ttl)


@app.get("/nolimit")                                  # baseline: no limiter at all
async def nolimit():
    return {"ok": True}

@app.get("/ping-naive", dependencies=[Depends(rate_limit_naive)])
async def ping_naive():
    return {"ok": True}

@app.get("/ping", dependencies=[Depends(rate_limit_lua)])
async def ping():
    return {"ok": True}