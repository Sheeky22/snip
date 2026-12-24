"""Run from the repo root with `backend/.venv/bin/python test/rate_limit_load.py`.

Requires PostgreSQL (`TEST_DATABASE_URL` or `DATABASE_URL`) and Redis
(`TEST_REDIS_URL`, or Redis DB 1 on the configured `REDIS_URL` host).
"""

import hashlib
import ipaddress
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
import secrets
import sys
from uuid import UUID, uuid4
from urllib.parse import urlsplit, urlunsplit

from dotenv import load_dotenv

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))
load_dotenv(BACKEND / ".env")

database_url = os.getenv("DATABASE_URL")
if not database_url:
    raise SystemExit("Set DATABASE_URL in backend/.env or TEST_DATABASE_URL in the environment.")
os.environ["DATABASE_URL"] = database_url

source_redis_url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
test_redis_url = os.getenv("TEST_REDIS_URL")
if not test_redis_url:
    parsed_redis_url = urlsplit(source_redis_url)
    test_redis_url = urlunsplit(parsed_redis_url._replace(path="/1"))
os.environ["REDIS_URL"] = test_redis_url
os.environ.setdefault("SECRET_KEY", secrets.token_urlsafe(32))

import jwt
import redis
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, delete, select

import auth
import main
import rate_limit
from linkCache import _serialize
from models import (
    Click,
    Link,
    LinkShare,
    OTPChallenge,
    OTPPurpose,
    Status,
    Tenants,
    User,
    UserRole,
    UserSessions,
    Workspace,
    WorkspaceMembers,
    WorkspaceRole,
)
from otpService import _hash_otp
from routes import inviteRoute, linkRoute
from db import engine


engine.echo = False
redis_client = redis.Redis.from_url(
    test_redis_url,
    decode_responses=True,
    socket_connect_timeout=2,
    socket_timeout=2,
)
RUN_ID = uuid4().hex
TENANT_ID = uuid4()
WORKSPACE_ID = uuid4()
MEMBER_ID = uuid4()
ADMIN_ID = uuid4()
INVITEE_ID = uuid4()
TENANT_DOMAIN = f"{RUN_ID}.example.invalid"
AUTH_TEST_EMAIL = f"email-limit-{RUN_ID}@example.com"
OTP_TEST_EMAIL = f"otp-limit-{RUN_ID}@example.com"
MEMBER_TOKEN = ""
ADMIN_TOKEN = ""
SESSION_IDS: list[UUID] = []
LINK_IDS: list[UUID] = []
SHORT_CODES: list[str] = []
OTP_IDS: list[UUID] = []
REDIS_KEYS: set[str] = set()
IP_BASE = int(ipaddress.IPv4Address("198.18.0.0")) + (
    int(RUN_ID[:8], 16) % (2**17 - 1024)
)
RESULTS = 0
TEST_DATA_CREATED = False


def _track_key(key: str) -> None:
    REDIS_KEYS.add(f"rate:{key}")


def _test_ip(offset: int) -> str:
    return str(ipaddress.IPv4Address(IP_BASE + offset))


def _email_key(email: str) -> str:
    return hashlib.sha256(email.strip().lower().encode()).hexdigest()


def _make_token(user_id: UUID, tenant_id: UUID, role: UserRole) -> str:
    session_id = uuid4()
    now = datetime.now(timezone.utc)
    with Session(engine) as session:
        session.add(UserSessions(
            sid=session_id,
            user_id=user_id,
            expires_at=now + timedelta(days=1),
            last_refreshed=now,
        ))
        session.commit()
    SESSION_IDS.append(session_id)
    return jwt.encode(
        {
            "id": str(user_id),
            "sid": str(session_id),
            "tenant_id": str(tenant_id),
            "role": role.value,
            "token_type": "access",
            "iat": now,
            "exp": now + timedelta(minutes=50),
        },
        auth.SECRET_KEY,
        algorithm=auth.ALGORITHM,
    )


def _seed_test_data() -> None:
    global MEMBER_TOKEN, ADMIN_TOKEN, TEST_DATA_CREATED
    SQLModel.metadata.create_all(engine)
    now = datetime.now(timezone.utc)
    with Session(engine) as session:
        tenant = Tenants(
            id=TENANT_ID,
            workspace_name=f"Rate limit test {RUN_ID}",
            domain=TENANT_DOMAIN,
        )
        member = User(
            id=MEMBER_ID,
            tenant_id=TENANT_ID,
            email=f"member-{RUN_ID}@{TENANT_DOMAIN}",
            name="Rate Limit Test Member",
            role=UserRole.MEMBER,
            hash_pwd="test-only",
            status=Status.ACTIVE,
        )
        admin = User(
            id=ADMIN_ID,
            tenant_id=TENANT_ID,
            email=f"admin-{RUN_ID}@{TENANT_DOMAIN}",
            name="Rate Limit Test Admin",
            role=UserRole.ADMIN,
            hash_pwd="test-only",
            status=Status.ACTIVE,
        )
        invitee = User(
            id=INVITEE_ID,
            tenant_id=TENANT_ID,
            email=f"invitee-{RUN_ID}@{TENANT_DOMAIN}",
            name="Rate Limit Test Invitee",
            role=UserRole.MEMBER,
            hash_pwd="test-only",
            status=Status.INVITED,
            invite_expiry_time=now + timedelta(days=2),
        )
        workspace = Workspace(
            id=WORKSPACE_ID,
            tenant_id=TENANT_ID,
            coordinator_id=MEMBER_ID,
            workspace_name=f"Rate limit workspace {RUN_ID}",
            description="Temporary workspace for the Redis integration test.",
        )
        session.add(tenant)
        session.add(member)
        session.add(admin)
        session.add(invitee)
        session.add(workspace)
        session.add(WorkspaceMembers(
            user_id=MEMBER_ID,
            workspace_id=WORKSPACE_ID,
            role=WorkspaceRole.COORDINATOR,
        ))
        session.commit()

    TEST_DATA_CREATED = True
    MEMBER_TOKEN = _make_token(MEMBER_ID, TENANT_ID, UserRole.MEMBER)
    ADMIN_TOKEN = _make_token(ADMIN_ID, TENANT_ID, UserRole.ADMIN)


def _request(
    client: TestClient,
    method: str,
    path: str,
    *,
    body: dict | None = None,
    ip: str | None = None,
    token: str | None = None,
    user_id: UUID | None = None,
):
    headers = {}
    if ip:
        headers["X-Forwarded-For"] = ip
        if path.startswith("/r/"):
            _track_key(f"redirect:ip:{ip}")
        elif path.startswith("/auth/"):
            _track_key(f"auth:ip:{ip}")
    if body and isinstance(body.get("email"), str) and path.startswith("/auth/"):
        _track_key(f"auth:email:{_email_key(body['email'])}")
    if token:
        headers["Authorization"] = f"Bearer {token}"
        if user_id:
            _track_key(f"authenticated:user:{user_id}")
    if path == "/invite/resend" and body:
        _track_key(f"invite-resend:user:{body['id']}")
    if path.startswith("/r/"):
        short_code = path.rsplit("/", 1)[-1]
        _track_key(f"redirect:link:{short_code}")
        _track_key(f"link-spike-alert:{short_code}")
    return client.request(method, path, json=body, headers=headers)


def _expect_status(response, expected: int, description: str) -> None:
    if response.status_code != expected:
        raise AssertionError(
            f"{description}: expected HTTP {expected}, got "
            f"{response.status_code}: {response.text}"
        )


def _expect_limited(response, description: str, limit: int | None = None) -> None:
    if response.status_code != 429 or "retry-after" not in response.headers:
        raise AssertionError(
            f"{description}: expected HTTP 429 with Retry-After, got "
            f"{response.status_code}: {response.text}"
        )
    if limit is not None and response.headers.get("x-ratelimit-limit") != str(limit):
        raise AssertionError(f"{description}: expected limit header {limit}.")


def _create_link(client: TestClient, destination: str, limit: int = 5) -> dict:
    response = _request(
        client,
        "POST",
        "/links",
        body={
            "workspace_id": str(WORKSPACE_ID),
            "destination_url": destination,
            "max_clicks_per_min": limit,
        },
        token=MEMBER_TOKEN,
        user_id=MEMBER_ID,
    )
    _expect_status(response, 200, "create test link")
    link = response.json()
    LINK_IDS.append(UUID(link["link_id"]))
    SHORT_CODES.append(link["short_code"])
    REDIS_KEYS.add(f"link:redirect:{link['short_code']}")
    _track_key(f"redirect:link:{link['short_code']}")
    _track_key(f"link-spike-alert:{link['short_code']}")
    return link


def _set_link_state(link_id: UUID, **changes) -> None:
    with Session(engine) as session:
        link = session.get(Link, link_id)
        if not link:
            raise AssertionError(f"test link {link_id} is missing from PostgreSQL.")
        for name, value in changes.items():
            setattr(link, name, value)
        session.add(link)
        session.commit()
        session.refresh(link)
        serialized = json.dumps(_serialize(link))
        short_code = link.short_code
    redis_client.set(f"link:redirect:{short_code}", serialized, ex=60)


def _test_shared_auth_email_limit(client: TestClient) -> None:
    _track_key(f"auth:email:{_email_key(AUTH_TEST_EMAIL)}")
    for index in range(5):
        response = _request(
            client,
            "POST",
            "/auth/login",
            body={"email": AUTH_TEST_EMAIL, "pwd": "wrong-password"},
            ip=_test_ip(index),
        )
        if response.status_code == 429:
            raise AssertionError(f"auth email was limited after only {index} requests.")
    _expect_limited(
        _request(
            client,
            "POST",
            "/auth/login",
            body={"email": AUTH_TEST_EMAIL, "pwd": "wrong-password"},
            ip=_test_ip(5),
        ),
        "shared auth email limit",
    )

    blocked_routes = [
        ("/auth/signup/otp/request", {
            "company_name": "Test",
            "domain_name": "example.invalid",
            "pwd": "Test-password-123!",
            "name": "Test",
            "email": AUTH_TEST_EMAIL,
        }),
        ("/auth/signup/otp/resend", {"email": AUTH_TEST_EMAIL}),
        ("/auth/otp/request", {"email": AUTH_TEST_EMAIL}),
        ("/auth/otp/resend", {"email": AUTH_TEST_EMAIL}),
        ("/auth/password-reset/otp/request", {"email": AUTH_TEST_EMAIL}),
    ]
    for index, (path, body) in enumerate(blocked_routes, start=10):
        _expect_limited(
            _request(client, "POST", path, body=body, ip=_test_ip(index)),
            f"shared auth email limit on {path}",
        )


def _test_otp_attempt_limit(client: TestClient) -> None:
    challenge_id = uuid4()
    OTP_IDS.append(challenge_id)
    with Session(engine) as session:
        session.add(OTPChallenge(
            id=challenge_id,
            email=OTP_TEST_EMAIL,
            otp_hash=_hash_otp("right-code", challenge_id, OTP_TEST_EMAIL, OTPPurpose.LOGIN),
            purpose=OTPPurpose.LOGIN,
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
        ))
        session.commit()

    for attempt in range(5):
        _expect_status(
            _request(
                client,
                "POST",
                "/auth/otp/verify",
                body={"email": OTP_TEST_EMAIL, "otp": "wrong-code"},
            ),
            400,
            f"OTP invalid attempt {attempt + 1}",
        )
    with Session(engine) as session:
        challenge = session.get(OTPChallenge, challenge_id)
        if not challenge or challenge.consumed_at is None:
            raise AssertionError("OTP challenge was not consumed after five invalid attempts.")


def _test_auth_ip_limit(client: TestClient) -> None:
    ip = _test_ip(100)
    for index in range(20):
        email = f"auth-ip-{RUN_ID}-{index}@example.com"
        _track_key(f"auth:email:{_email_key(email)}")
        response = _request(
            client,
            "POST",
            "/auth/otp/request",
            body={"email": email},
            ip=ip,
        )
        if response.status_code == 429:
            raise AssertionError(f"auth IP was limited after only {index} requests.")
    _expect_limited(
        _request(
            client,
            "POST",
            "/auth/otp/request",
            body={"email": f"auth-ip-final-{RUN_ID}@example.com"},
            ip=ip,
        ),
        "auth IP limit",
    )


def _test_redirect_ip_limit(client: TestClient) -> None:
    ip = _test_ip(500)
    missing_code = f"Z{RUN_ID[:6]}"
    for index in range(300):
        response = _request(client, "GET", f"/r/{missing_code}", ip=ip)
        if response.status_code == 429:
            raise AssertionError(f"redirect IP was limited after only {index} requests.")
    _expect_limited(
        _request(client, "GET", f"/r/{missing_code}", ip=ip),
        "redirect IP limit",
        300,
    )


def _test_per_link_limit(client: TestClient) -> None:
    link = _create_link(client, "https://example.com/rate-limit-check", limit=3)
    for index in range(3):
        response = _request(
            client,
            "GET",
            f"/r/{link['short_code']}",
            ip=_test_ip(700 + index),
        )
        _expect_status(response, 302, f"per-link request {index + 1}")
    _expect_limited(
        _request(
            client,
            "GET",
            f"/r/{link['short_code']}",
            ip=_test_ip(710),
        ),
        "per-link limit across IPs",
        3,
    )


def _test_inactive_links_do_not_consume_quota(client: TestClient) -> None:
    inactive_states = [
        (
            "expired",
            {"expiry_timestamp": datetime.now(timezone.utc) - timedelta(seconds=1)},
            {"expiry_timestamp": None},
        ),
        (
            "trashed",
            {"trashed_at": datetime.now(timezone.utc)},
            {"trashed_at": None},
        ),
    ]
    for index, (state, inactive, active) in enumerate(inactive_states):
        link = _create_link(client, f"https://example.com/{state}-quota", limit=1)
        rate_key = f"rate:redirect:link:{link['short_code']}"
        redis_client.delete(rate_key)
        _set_link_state(UUID(link["link_id"]), **inactive)
        _expect_status(
            _request(
                client,
                "GET",
                f"/r/{link['short_code']}",
                ip=_test_ip(720 + index * 10),
            ),
            410,
            f"{state} link redirect",
        )
        if redis_client.zcard(rate_key) != 0:
            raise AssertionError(f"{state} link consumed its per-link quota.")

        _set_link_state(UUID(link["link_id"]), **active)
        _expect_status(
            _request(
                client,
                "GET",
                f"/r/{link['short_code']}",
                ip=_test_ip(721 + index * 10),
            ),
            302,
            f"first active redirect after {state}",
        )
        _expect_limited(
            _request(
                client,
                "GET",
                f"/r/{link['short_code']}",
                ip=_test_ip(722 + index * 10),
            ),
            f"active quota after {state}",
            1,
        )


def _test_edit_trash_restore_and_cache_miss(client: TestClient) -> None:
    original_url = "https://example.com/original"
    edited_url = "https://example.com/edited"
    link = _create_link(client, original_url, limit=5)
    cache_key = f"link:redirect:{link['short_code']}"

    edited = _request(
        client,
        "PATCH",
        f"/links/{link['link_id']}",
        body={"destination_url": edited_url},
        token=MEMBER_TOKEN,
        user_id=MEMBER_ID,
    )
    _expect_status(edited, 200, "edit link")
    cached = redis_client.get(cache_key)
    if not cached or json.loads(cached)["destination_url"] != edited_url:
        raise AssertionError("editing the link did not update its Redis cache entry.")
    _expect_status(
        _request(client, "GET", f"/r/{link['short_code']}", ip=_test_ip(740)),
        302,
        "redirect after link edit",
    )
    response = _request(client, "GET", f"/r/{link['short_code']}", ip=_test_ip(741))
    _expect_status(response, 302, "redirect after link edit")
    if response.headers.get("location") != edited_url:
        raise AssertionError("redirect did not use the edited destination.")

    redis_client.delete(cache_key)
    miss_response = _request(
        client,
        "GET",
        f"/r/{link['short_code']}",
        ip=_test_ip(742),
    )
    _expect_status(miss_response, 302, "redirect after cache miss")
    refilled = redis_client.get(cache_key)
    if not refilled or json.loads(refilled)["destination_url"] != edited_url:
        raise AssertionError("PostgreSQL cache-miss refill did not restore the edited link.")

    quota_key = f"rate:redirect:link:{link['short_code']}"
    before_trash = redis_client.zcard(quota_key)
    trashed = _request(
        client,
        "POST",
        f"/links/{link['link_id']}/trash",
        token=MEMBER_TOKEN,
        user_id=MEMBER_ID,
    )
    _expect_status(trashed, 200, "trash link")
    cached = redis_client.get(cache_key)
    if not cached or not json.loads(cached)["trashed_at"]:
        raise AssertionError("trashing the link did not update its Redis cache entry.")
    _expect_status(
        _request(client, "GET", f"/r/{link['short_code']}", ip=_test_ip(743)),
        410,
        "redirect for trashed link",
    )
    if redis_client.zcard(quota_key) != before_trash:
        raise AssertionError("trashed link consumed per-link quota.")

    restored = _request(
        client,
        "POST",
        f"/links/{link['link_id']}/restore",
        token=MEMBER_TOKEN,
        user_id=MEMBER_ID,
    )
    _expect_status(restored, 200, "restore link")
    cached = redis_client.get(cache_key)
    if not cached or json.loads(cached)["trashed_at"] is not None:
        raise AssertionError("restoring the link did not update its Redis cache entry.")
    response = _request(
        client,
        "GET",
        f"/r/{link['short_code']}",
        ip=_test_ip(744),
    )
    _expect_status(response, 302, "redirect after restore")
    if response.headers.get("location") != edited_url:
        raise AssertionError("restored link did not redirect to its edited destination.")


def _test_authenticated_user_limit(client: TestClient) -> None:
    key = f"rate:authenticated:user:{MEMBER_ID}"
    _track_key(f"authenticated:user:{MEMBER_ID}")
    redis_client.delete(key)
    for index in range(120):
        response = _request(
            client,
            "GET",
            "/workspace/",
            ip=_test_ip(800 + index),
            token=MEMBER_TOKEN,
            user_id=MEMBER_ID,
        )
        _expect_status(response, 200, f"authenticated request {index + 1}")
    _expect_limited(
        _request(
            client,
            "GET",
            "/workspace/",
            ip=_test_ip(920),
            token=MEMBER_TOKEN,
            user_id=MEMBER_ID,
        ),
        "authenticated user limit",
        120,
    )


def _test_invite_resend_limit(client: TestClient) -> None:
    body = {"id": str(INVITEE_ID)}
    for index in range(5):
        response = _request(
            client,
            "POST",
            "/invite/resend",
            body=body,
            ip=_test_ip(930 + index),
            token=ADMIN_TOKEN,
            user_id=ADMIN_ID,
        )
        _expect_status(response, 200, f"invite resend {index + 1}")
    _expect_limited(
        _request(
            client,
            "POST",
            "/invite/resend",
            body=body,
            ip=_test_ip(935),
            token=ADMIN_TOKEN,
            user_id=ADMIN_ID,
        ),
        "invite resend user/day limit",
        5,
    )


def _cleanup() -> None:
    if TEST_DATA_CREATED:
        with Session(engine) as session:
            if LINK_IDS:
                session.exec(delete(Click).where(Click.link_id.in_(LINK_IDS)))
                session.exec(delete(LinkShare).where(LinkShare.link_id.in_(LINK_IDS)))
                session.exec(delete(Link).where(Link.link_id.in_(LINK_IDS)))
            if OTP_IDS:
                session.exec(delete(OTPChallenge).where(OTPChallenge.id.in_(OTP_IDS)))
            if SESSION_IDS:
                session.exec(delete(UserSessions).where(UserSessions.sid.in_(SESSION_IDS)))
            session.exec(delete(WorkspaceMembers).where(
                WorkspaceMembers.workspace_id == WORKSPACE_ID
            ))
            session.exec(delete(Workspace).where(Workspace.id == WORKSPACE_ID))
            session.exec(delete(User).where(User.id.in_([MEMBER_ID, ADMIN_ID, INVITEE_ID])))
            session.exec(delete(Tenants).where(Tenants.id == TENANT_ID))
            session.commit()
            if any(
                session.get(model, record_id) is not None
                for model, record_ids in (
                    (Link, LINK_IDS),
                    (OTPChallenge, OTP_IDS),
                    (UserSessions, SESSION_IDS),
                )
                for record_id in record_ids
            ):
                raise RuntimeError("Temporary test rows remain in PostgreSQL after cleanup.")
            if (
                session.get(Tenants, TENANT_ID)
                or session.get(Workspace, WORKSPACE_ID)
                or any(session.get(User, user_id) for user_id in (MEMBER_ID, ADMIN_ID, INVITEE_ID))
                or session.exec(
                    select(WorkspaceMembers.id).where(
                        WorkspaceMembers.workspace_id == WORKSPACE_ID
                    )
                ).first()
            ):
                raise RuntimeError("Temporary test fixtures remain in PostgreSQL after cleanup.")

    cache_keys = {f"link:redirect:{code}" for code in SHORT_CODES}
    all_keys = REDIS_KEYS | cache_keys
    if all_keys:
        redis_client.delete(*all_keys)
        if redis_client.exists(*all_keys):
            raise RuntimeError("Temporary test keys remain in Redis after cleanup.")
    print("Cleanup complete: temporary PostgreSQL rows and Redis keys removed.")


def _run_case(name: str, test, client: TestClient) -> None:
    global RESULTS
    test(client)
    RESULTS += 1
    print(f"PASS {name}")


async def _no_external_effect(*_args, **_kwargs):
    return True


def _patch_external_effects() -> None:
    async def no_cache_warm():
        return 0

    main.warm_active_link_cache = no_cache_warm
    rate_limit.TRUST_PROXY = True
    linkRoute.upload_qr = lambda *_args, **_kwargs: None
    linkRoute.publish_click = _no_external_effect
    linkRoute.publish_trash = _no_external_effect
    linkRoute.publish_notification = _no_external_effect
    inviteRoute.issue_magic_link = _no_external_effect


def main_test() -> None:
    global RESULTS
    try:
        redis_client.ping()
        _seed_test_data()
        _patch_external_effects()
        with TestClient(main.app, follow_redirects=False) as client:
            _run_case("shared auth email limit", _test_shared_auth_email_limit, client)
            _run_case("OTP attempt limit", _test_otp_attempt_limit, client)
            _run_case("auth IP limit", _test_auth_ip_limit, client)
            _run_case("redirect IP limit", _test_redirect_ip_limit, client)
            _run_case("creator-configured per-link limit", _test_per_link_limit, client)
            _run_case("expired/trashed links do not consume quota", _test_inactive_links_do_not_consume_quota, client)
            _run_case("edit, trash, restore, and cache-miss refill", _test_edit_trash_restore_and_cache_miss, client)
            _run_case("authenticated user limit", _test_authenticated_user_limit, client)
            _run_case("invite resend limit", _test_invite_resend_limit, client)
    except Exception as exc:
        print(f"FAIL Redis integration test: {type(exc).__name__}: {exc}", flush=True)
        raise
    finally:
        try:
            _cleanup()
        finally:
            redis_client.close()
            engine.dispose()
    print(f"\nAll {RESULTS} Redis integration checks passed.")


if __name__ == "__main__":
    main_test()
