import random, redis
r = redis.Redis(decode_responses=True)
r.flushdb()
FIXED_WINDOW_LUA = """
local count = redis.call('INCR', KEYS[1])
local ttl   = redis.call('TTL',  KEYS[1])
if ttl < 0 then
  redis.call('EXPIRE', KEYS[1], ARGV[1])
  ttl = tonumber(ARGV[1])
end
return {count, ttl}
"""
fixed_window = r.register_script(FIXED_WINDOW_LUA)
script = r.register_script(open("rl.lua").read())   # paste the Lua above into rl.lua

def orphans(prefix):
    return sum(1 for k in r.scan_iter(f"{prefix}*") if r.ttl(k) == -1)

random.seed(1)
for i in range(1000):
    k = f"rl:naive:{i}"
    r.incr(k)
    if random.random() < 0.1:
        continue                    # "crash" between INCR and EXPIRE
    r.expire(k, 60)
print("naive orphans:", orphans("rl:naive:"))     # ~100

for i in range(1000):
    if random.random() < 0.1:
        continue                    # a crash can only happen BEFORE or AFTER the script
    script(keys=[f"rl:lua:{i}"], args=[60])
print("lua orphans:  ", orphans("rl:lua:"))       # 0

# self-healing: re-run the script on an orphan
orphan = next(k for k in r.scan_iter("rl:naive:*") if r.ttl(k) == -1)
script(keys=[orphan], args=[60])
print("healed TTL:", r.ttl(orphan))               # 60