import base64
import hashlib
import secrets
from functools import lru_cache

import httpx
import jwt
from fastapi import HTTPException

from oauth import config

VALID_ISSUERS = {"https://accounts.google.com", "accounts.google.com"}


@lru_cache(maxsize=1)
def discovery():
    try:
        response = httpx.get(config.DISCOVERY_URL, timeout=10)
        response.raise_for_status()
        return response.json()
    except httpx.HTTPError as exc:
        raise HTTPException(502, "Google OAuth discovery is unavailable.") from exc


@lru_cache(maxsize=1)
def jwks_client():
    return jwt.PyJWKClient(discovery()["jwks_uri"])


def make_pkce_pair():
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def exchange_code(code: str, verifier: str):
    try:
        response = httpx.post(
            discovery()["token_endpoint"],
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": config.REDIRECT_URI,
                "client_id": config.CLIENT_ID,
                "client_secret": config.CLIENT_SECRET,
                "code_verifier": verifier,
            },
            timeout=10,
        )
        response.raise_for_status()
        return response.json()
    except httpx.HTTPError as exc:
        raise HTTPException(400, "Google authorization code could not be exchanged.") from exc


def validate_id_token(id_token: str, expected_nonce: str):
    try:
        key = jwks_client().get_signing_key_from_jwt(id_token).key
        claims = jwt.decode(
            id_token,
            key,
            algorithms=["RS256"],
            audience=config.CLIENT_ID,
            options={"require": ["iss", "sub", "aud", "exp", "iat", "nonce"]},
            leeway=60,
        )
    except (jwt.PyJWTError, httpx.HTTPError) as exc:
        raise HTTPException(400, "Google ID token is invalid.") from exc
    if claims["iss"] not in VALID_ISSUERS:
        raise HTTPException(400, "Google ID token issuer is invalid.")
    if claims.get("azp") and claims["azp"] != config.CLIENT_ID:
        raise HTTPException(400, "Google ID token authorized party is invalid.")
    if claims.get("nonce") != expected_nonce:
        raise HTTPException(400, "Google ID token nonce is invalid.")
    if claims.get("email_verified") is not True or not claims.get("email"):
        raise HTTPException(403, "Google account must have a verified email.")
    return claims
