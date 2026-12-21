# concurrency_test.py
import asyncio, collections, sys, uuid, httpx

async def main(path):
    ip = f"10.9.{uuid.uuid4().int % 250}.{uuid.uuid4().int % 250}"
    async with httpx.AsyncClient(base_url="http://localhost:8000",
                                 headers={"X-Forwarded-For": ip}) as c:
        rs = await asyncio.gather(*[c.get(path) for _ in range(200)])
    print(path, collections.Counter(r.status_code for r in rs))

asyncio.run(main(sys.argv[1]))