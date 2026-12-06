import hashlib
import hmac
import json
import logging
import secrets
from datetime import datetime, timedelta

# How long an admin-issued one-time password stays usable before the admin
# must re-issue it. Long enough to hand someone a password in the evening and
# have them sign in the next day.
TEMP_PASSWORD_TTL_HOURS = 48


from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.services.themes import DEFAULT_THEME
from app.services import handover
from app.services.timezones import normalize_zone_name
from app.config import settings
from app.db import get_db
from app.dependencies.auth import get_current_user
from app.models.user import User
from app.schemas.auth import (
    AccountUpdateRequest,
    AdminSetupRequest,
    AuthResponse,
    HandoverCodeResponse,
    HandoverRedeemRequest,
    LoginRequest,
    SetupStatusResponse,
    UserResponse,
    PasswordRecoveryRequest,
    RecoveryCodesResponse,
    PreferencesUpdateRequest,
)
from app.services.auth import (
    admin_exists,
    create_access_token,
    decode_access_token,
    get_user_by_username,
    hash_password,
    set_session_cookie,
    verify_password,
)
from app.services.rate_limit import (
    login_limiter,
    login_request_limiter,
    recovery_limiter,
    recovery_request_limiter,
    username_login_limiter,
    username_recovery_limiter,
)
from app.services.sessions import end_session, end_user_sessions, start_session

logger = logging.getLogger(__name__)

# A bcrypt hash of nothing anyone can sign in with. Verified against when the
# username does not exist, so a wrong password costs the same 200 ms whether
# or not the account is real — the difference was a 200× timing oracle for
# usernames, measurable over the internet.
DUMMY_PASSWORD_HASH = hash_password(secrets.token_hex(16))

router = APIRouter(tags=["auth"])


def set_auth_cookie(response: Response, token: str):
    # The attributes live with the token helpers, because the middleware that
    # renews a session mid-use has to write exactly the same cookie.
    set_session_cookie(response, token)


def client_address(request: Request) -> str:
    """The address the request came from, as the server is allowed to know it.

    Behind a reverse proxy this is the proxy's address unless the proxy is
    named in FORWARDED_ALLOW_IPS, in which case it is the client's.
    """
    return request.client.host if request.client else "unknown"


def rate_limit_key(request: Request, username: str) -> str:
    return f"{client_address(request)}:{username.strip().lower()}"


def refuse_a_flood(limiter, request: Request, what: str) -> None:
    """Count this request against its address, and refuse it past the limit.

    Called first, before the account is looked up or anything is hashed: the
    point is that a request over the limit costs the server nothing.
    """
    retry_after = limiter.consume_attempt(client_address(request))
    if retry_after:
        logger.warning("%s refused for %s: too many requests from that address", what, client_address(request))
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many requests. Try again later.",
            headers={"Retry-After": str(retry_after)},
        )


def username_key(username: str) -> str:
    """Key for the per-username ceiling, which ignores the client address."""
    return username.strip().lower()


def raise_if_rate_limited(limiter, key: str):
    retry_after = limiter.retry_after_seconds(key)

    if retry_after:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed attempts. Try again later.",
            headers={"Retry-After": str(retry_after)},
        )

def generate_recovery_codes(count: int = 10) -> list[str]:
    return [secrets.token_hex(5).upper() for _ in range(count)]


def _recovery_code_digest(code: str) -> str:
    """A keyed hash, not bcrypt.

    Recovery codes are random 40-bit values, so the slow hash that protects
    guessable passwords buys nothing here — and ten bcrypt verifications per
    unauthenticated request made the endpoint a two-second CPU amplifier.
    HMAC with the server secret is constant-time and a thousand times cheaper.
    """
    return hmac.new(
        settings.auth_secret_key.encode("utf-8"),
        code.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def hash_recovery_codes(codes: list[str]) -> str:
    return json.dumps([_recovery_code_digest(code) for code in codes])


def _recovery_code_matches(code: str, stored: str) -> bool:
    # Codes issued before the HMAC scheme are bcrypt hashes; they keep working
    # until regenerated.
    if stored.startswith("$2"):
        return verify_password(code, stored)

    return hmac.compare_digest(_recovery_code_digest(code), stored)


def verify_and_consume_recovery_code(user: User, recovery_code: str) -> bool:
    if not user.recovery_codes_hashes:
        return False

    code = recovery_code.strip().upper()

    try:
        hashes = json.loads(user.recovery_codes_hashes)
    except json.JSONDecodeError:
        return False

    matched_index = None

    for index, code_hash in enumerate(hashes):
        if _recovery_code_matches(code, code_hash):
            matched_index = index
            break

    if matched_index is None:
        return False

    user.recovery_codes_hashes = json.dumps(
        [code_hash for index, code_hash in enumerate(hashes) if index != matched_index]
    )

    return True

def configured_setup_token() -> str | None:
    """The operator's setup token, or None when none has been set (or only blanks)."""
    token = (settings.setup_token or "").strip()
    return token or None


@router.get("/auth/setup-status", response_model=SetupStatusResponse)
def get_setup_status(db: Session = Depends(get_db)):
    return {
        "admin_exists": admin_exists(db),
        # Always: the first admin cannot be made without it.
        "setup_token_required": True,
        # Whether whoever runs the server has set one yet. Until they have,
        # nobody can make the first admin, and the setup page says how.
        "setup_token_configured": configured_setup_token() is not None,
    }


@router.post("/auth/setup-admin", response_model=AuthResponse)
def setup_admin(
    payload: AdminSetupRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    username = payload.username.strip()

    if admin_exists(db):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Admin account already exists",
        )

    # Whoever makes the first admin owns the server, so they must show they
    # are the one running it: the setup token is something only the operator
    # can have set. It used to be optional, and an instance without one
    # belonged to whoever reached its setup page first. Now there is no
    # setup without it: until the operator sets SETUP_TOKEN the answer is a
    # 503 and no account is made, whoever asks.
    setup_token = configured_setup_token()
    if setup_token is None:
        logger.warning(
            "Refused setup-admin from %s: SETUP_TOKEN is not set, so the first admin cannot be created yet",
            client_address(request),
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The server operator must configure SETUP_TOKEN before creating the first admin.",
        )

    # As bytes: compare_digest refuses text that is not ASCII, and what a
    # stranger types into the field is not the server's to crash on.
    if not secrets.compare_digest(
        (payload.setup_token or "").strip().encode("utf-8"),
        setup_token.encode("utf-8"),
    ):
        logger.warning(
            "Rejected setup-admin attempt from %s (bad or missing setup token)",
            client_address(request),
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="A valid setup token is required.",
        )

    existing_user = get_user_by_username(db, username)
    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Username already exists",
        )

    user = User(
        username=username,
        password_hash=hash_password(payload.password),
        role="admin",
        is_active=True,
    )

    recovery_codes = generate_recovery_codes()
    user.recovery_codes_hashes = hash_recovery_codes(recovery_codes)
    
    db.add(user)
    db.commit()
    db.refresh(user)

    # A hijacked first-run is otherwise invisible; this is the one line that
    # tells the owner an admin was created and from where.
    logger.warning(
        "First-run admin account %r created from %s",
        user.username,
        request.client.host if request.client else "unknown",
    )

    token = create_access_token(user, start_session(db, user).id)
    set_auth_cookie(response, token)

    return {"user": user}


@router.post("/auth/login", response_model=AuthResponse)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    # Before anything else, and before anything that costs: how many sign-in
    # requests this address has made. Over the limit, the request ends here
    # with no account looked up and no password hashed.
    refuse_a_flood(login_request_limiter, request, "Login")

    # Then two tiers that count failures, treated differently on purpose.
    # The tier keyed on address and username together is
    # checked only after a failed password: behind a proxy that is not
    # trusted to say who the client is, every client shares one address, and
    # ten wrong guesses by anyone used to lock everyone out, the account's
    # owner typing the right password included. The per-username tier is
    # checked before the password, right or wrong: it is keyed on the
    # account, so a shared address cannot trip it for a bystander, and a
    # limiter that never blocks a correct guess does not stop a brute force
    # at all, it only prices it at one bcrypt per attempt.
    limiter_key = rate_limit_key(request, payload.username)
    name_key = username_key(payload.username)

    held_for = username_login_limiter.retry_after_seconds(name_key)
    if held_for:
        logger.warning(
            "Login for %r refused: the account is held after too many failed attempts (latest from %s)",
            payload.username.strip(),
            request.client.host if request.client else "unknown",
        )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed attempts. Try again later.",
            headers={"Retry-After": str(held_for)},
        )

    user = get_user_by_username(db, payload.username.strip())

    # Verify against a dummy hash when the account does not exist, so the
    # request costs the same either way.
    password_ok = verify_password(
        payload.password,
        user.password_hash if user else DUMMY_PASSWORD_HASH,
    )

    if not user or not password_ok:
        login_limiter.record_failure(limiter_key)
        username_login_limiter.record_failure(name_key)

        # First tier, per client address; second tier, per username, which
        # survives an attacker rotating addresses. Either one past its limit
        # answers 429 with how long to wait.
        retry_after = max(
            login_limiter.retry_after_seconds(limiter_key),
            username_login_limiter.retry_after_seconds(name_key),
        )

        if retry_after:
            logger.warning(
                "Login for %r refused: too many failed attempts across clients "
                "(latest from %s)",
                payload.username.strip(),
                request.client.host if request.client else "unknown",
            )
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many failed attempts. Try again later.",
                headers={"Retry-After": str(retry_after)},
            )

        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User is inactive",
        )

    # An admin-issued one-time password that was never redeemed is a standing
    # guessable credential. Past its lifetime the account needs a fresh one.
    if (
        user.must_change_password
        and user.temp_password_issued_at is not None
        and datetime.utcnow() - user.temp_password_issued_at
        > timedelta(hours=TEMP_PASSWORD_TTL_HOURS)
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "This one-time password has expired. Ask an admin to reset it."
            ),
        )

    # (The address's request count is not cleared: a right password does
    # not buy an address more requests.)
    login_limiter.record_success(limiter_key)
    username_login_limiter.record_success(name_key)

    token = create_access_token(user, start_session(db, user).id)
    set_auth_cookie(response, token)

    return {"user": user}


@router.post("/auth/handover", response_model=HandoverCodeResponse)
def create_handover_code(current_user: User = Depends(get_current_user)):
    """A one-time code this signed-in device can hand to another one.

    For a device that is awkward to type on: a phone asks, passes the code
    to its own watch, and the watch redeems it below. Good for two minutes
    and one use. Asking needs a live session, so the code is worth no more
    than the session that asked for it, and it cannot be asked for by an
    account that still has to choose a password.
    """
    return {
        "code": handover.issue(current_user.id),
        "expires_in": handover.CODE_LIFETIME_SECONDS,
    }


@router.post("/auth/handover/redeem", response_model=AuthResponse)
def redeem_handover_code(
    payload: HandoverRedeemRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    """Trade a one-time code for a session of this device's own.

    Counted against the address like a sign-in, before the code is looked
    at. A wrong, spent or expired code all get the same answer.
    """
    refuse_a_flood(login_request_limiter, request, "Sign-in code")

    user_id = handover.redeem(payload.code)
    user = db.get(User, user_id) if user_id is not None else None

    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="This sign-in code is not valid any more.",
        )

    token = create_access_token(user, start_session(db, user).id)
    set_auth_cookie(response, token)

    return {"user": user}


@router.get("/auth/me", response_model=UserResponse)
def get_me(current_user: User = Depends(get_current_user)):
    return current_user


@router.patch("/auth/me", response_model=AuthResponse)
def update_me(
    payload: AccountUpdateRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not verify_password(payload.current_password, current_user.password_hash):
        # A wrong current password is a mistake in the form, not a dead
        # session — the cookie that authenticated this request is fine. A 401
        # here made the clients treat it as an expiry and sign the person
        # out, hiding the one message that would have helped.
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect",
        )

    new_username = payload.username.strip() if payload.username else current_user.username

    if new_username != current_user.username:
        existing_user = get_user_by_username(db, new_username)
        if existing_user and existing_user.id != current_user.id:
            # The same words as any other refusal of the name: "already
            # exists" let any signed-in user walk the user table.
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="That username is not available",
            )

        current_user.username = new_username

    password_changed = False
    if payload.new_password or payload.confirm_password:
        if not payload.new_password or not payload.confirm_password:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Enter and confirm the new password",
            )

        if payload.new_password != payload.confirm_password:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="New passwords do not match",
            )

        current_user.password_hash = hash_password(payload.new_password)
        # A real password of their own choosing lifts the temp-password hold.
        current_user.must_change_password = False
        current_user.temp_password_issued_at = None
        password_changed = True

    db.commit()
    db.refresh(current_user)

    # The session this request came in on carries on, under a token that
    # matches the new name and password. Every other session of the account
    # is ended: a changed password is the owner saying the old one may have
    # been somebody else's.
    session_id = request.state.session_id
    if password_changed:
        end_user_sessions(db, current_user.id, keep=session_id)

    token = create_access_token(current_user, session_id)
    set_auth_cookie(response, token)

    return {"user": current_user}

@router.post("/auth/recovery-codes", response_model=RecoveryCodesResponse)
def regenerate_recovery_codes(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    recovery_codes = generate_recovery_codes()
    current_user.recovery_codes_hashes = hash_recovery_codes(recovery_codes)

    db.commit()

    return {"recovery_codes": recovery_codes}


@router.patch("/auth/me/preferences", response_model=UserResponse, tags=["auth"])
def update_preferences(
    payload: PreferencesUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """A preference, not a credential: no password asked.

    The account route above re-fingerprints the session and insists on the
    current password, which is right for a username or password and wrong
    for a time zone. Allowed to an account still owing a password, too.
    """
    sent = payload.model_fields_set

    if "timezone" in sent:
        if payload.timezone is None or not payload.timezone.strip():
            current_user.timezone = None
        else:
            zone = normalize_zone_name(payload.timezone)
            if zone is None:
                raise HTTPException(status_code=422, detail=f"Unknown time zone: {payload.timezone}")
            current_user.timezone = zone

    # The look the account wears: checked against the server's list by the
    # schema, so an unknown theme is a 422 before it gets here.
    if "theme" in sent:
        current_user.theme = None if payload.theme in (None, DEFAULT_THEME) else payload.theme
    if "theme_seasonal" in sent:
        current_user.theme_seasonal = bool(payload.theme_seasonal)
    if "theme_southern" in sent:
        current_user.theme_southern = bool(payload.theme_southern)

    db.commit()
    db.refresh(current_user)
    return current_user


@router.post("/auth/recover-password")
def recover_password(
    payload: PasswordRecoveryRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    refuse_a_flood(recovery_request_limiter, request, "Password recovery")

    limiter_key = rate_limit_key(request, payload.username)
    name_key = username_key(payload.username)
    raise_if_rate_limited(recovery_limiter, limiter_key)
    raise_if_rate_limited(username_recovery_limiter, name_key)

    if payload.new_password != payload.confirm_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New passwords do not match",
        )

    user = get_user_by_username(db, payload.username.strip())

    if not user or not user.is_active or not user.recovery_codes_hashes:
        # One dummy verification, so an account with no codes (or none at
        # all) answers in the same time as one with them.
        verify_password(payload.recovery_code, DUMMY_PASSWORD_HASH)
        recovery_limiter.record_failure(limiter_key)
        username_recovery_limiter.record_failure(name_key)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or recovery code",
        )

    if not verify_and_consume_recovery_code(user, payload.recovery_code):
        recovery_limiter.record_failure(limiter_key)
        username_recovery_limiter.record_failure(name_key)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or recovery code",
        )

    recovery_limiter.record_success(limiter_key)
    username_recovery_limiter.record_success(name_key)

    user.password_hash = hash_password(payload.new_password)
    # Recovering with a code is the user choosing their own password, so any
    # pending admin-issued temp password is spent. (Changing the hash also
    # invalidates every outstanding session via the token's "pwd" claim.)
    user.must_change_password = False
    user.temp_password_issued_at = None

    db.commit()

    # Whoever had a session under the old password is signed out, on the
    # server and not only by the token no longer matching.
    end_user_sessions(db, user.id)

    return {"message": "Password reset successfully"}

@router.post("/auth/logout")
def logout(
    response: Response,
    db: Session = Depends(get_db),
    access_token: str | None = Cookie(default=None, alias=settings.auth_cookie_name),
):
    # The session is ended here, on the server, and that is committed before
    # anything is said to the client: clearing the cookie only clears the
    # browser's copy, and a copy taken before signing out used to go on
    # working until the token's own date. A cookie that is missing, forged,
    # past its date, or names a session already ended is signed out all the
    # same: the answer to "sign me out" is never "you are not signed in".
    payload = decode_access_token(access_token, allow_expired=True) if access_token else None
    if payload and not payload.get("purpose"):
        end_session(db, payload.get("sid"))

    # Attributes must match set_auth_cookie or some browsers keep the cookie.
    response.delete_cookie(
        key=settings.auth_cookie_name,
        path="/",
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
    )

    return {"message": "Logged out"}