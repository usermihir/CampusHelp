import logging
from uuid import UUID
from fastapi import APIRouter, HTTPException, Request, status, Depends
from slowapi import Limiter
from slowapi.util import get_remote_address
from fastapi.security import HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, text

from app.database import get_db
from app.models import User, UserRole
from app.supabase_client import (
    request_otp_via_supabase,
    verify_otp_via_supabase,
    get_user_from_token,
    sign_in_with_password,
    admin_update_user_password,
    admin_create_user,
)
from app.services.jwt_service import create_temporary_token, verify_temporary_token
from pydantic import BaseModel, EmailStr, field_validator

logger = logging.getLogger("kgp_auth")
router = APIRouter(prefix="/api/auth", tags=["auth"])
limiter = Limiter(key_func=get_remote_address)
security = HTTPBearer()

# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def _normalize_email(email: str) -> str:
    return str(email).strip().lower()

def _assert_kgp_email(email: str) -> None:
    domain = email.rsplit("@", 1)[-1]
    if domain != "kgpian.iitkgp.ac.in":
        raise HTTPException(
            status_code=400,
            detail="Only @kgpian.iitkgp.ac.in email addresses are allowed.",
        )

# ---------------------------------------------------------------------------
# Request / response models
# ---------------------------------------------------------------------------

class OTPRequest(BaseModel):
    email: EmailStr

    @field_validator("email")
    @classmethod
    def normalize(cls, v: str) -> str:
        return _normalize_email(v)


class OTPVerify(BaseModel):
    email: EmailStr
    token: str

    @field_validator("email")
    @classmethod
    def normalize(cls, v: str) -> str:
        return _normalize_email(v)

    @field_validator("token")
    @classmethod
    def strip_token(cls, v: str) -> str:
        return v.strip()


class SetPasswordRequest(BaseModel):
    signup_temp_token: str
    password: str


class SignupRequest(BaseModel):
    email: EmailStr
    password: str

    @field_validator("email")
    @classmethod
    def normalize(cls, v: str) -> str:
        return _normalize_email(v)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str

    @field_validator("email")
    @classmethod
    def normalize(cls, v: str) -> str:
        return _normalize_email(v)


# ---------------------------------------------------------------------------
# Auth dependency — keep this working as before for all protected endpoints
# ---------------------------------------------------------------------------

def get_current_user(
    request: Request,
    db: AsyncSession = Depends(get_db),
    auth: str = Depends(security),
) -> UUID:
    """Dependency that extracts the Supabase UUID from the Bearer token."""
    try:
        user_data = get_user_from_token(auth.credentials)
    except Exception as e:
        logger.error(f"Auth error: {e}")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication credentials",
        )
    return UUID(user_data["id"])


# ---------------------------------------------------------------------------
# NEW: Unified passwordless OTP endpoints
# ---------------------------------------------------------------------------

@router.post("/request-otp", status_code=status.HTTP_200_OK)
@limiter.limit("5/hour")
async def request_otp(request: Request, payload: OTPRequest):
    """
    Step 1 — Send a 6-digit OTP to the user's KGPian email.
    Works for both new (signup) and existing (login) accounts.
    Supabase handles OTP generation, storage, expiry and delivery.
    """
    email = payload.email          # already normalised by validator
    _assert_kgp_email(email)

    try:
        await request_otp_via_supabase(email)
    except Exception as e:
        logger.error(f"OTP request failed for {email}: {e}")
        raise HTTPException(
            status_code=502,
            detail="Failed to send OTP. Please try again in a moment.",
        )

    return {"message": "OTP sent to your email. It expires in 5 minutes."}


@router.post("/verify-otp", status_code=status.HTTP_200_OK)
@limiter.limit("10/hour")
async def verify_otp(
    request: Request,
    payload: OTPVerify,
    db: AsyncSession = Depends(get_db),
):
    """
    Step 2 — Verify the OTP.
    • Supabase validates the code and returns a session.
    • We upsert the user into the local DB (new users get a STUDENT role).
    • Returns access_token, refresh_token, and is_new_user flag.
    """
    email = payload.email          # already normalised by validator
    _assert_kgp_email(email)

    # 1. Verify with Supabase
    try:
        session = await verify_otp_via_supabase(email, payload.token)
    except Exception as e:
        logger.warning(f"OTP verification failed for {email}: {e}")
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired OTP. Please request a new one.",
        )

    # 2. Extract the Supabase user UUID from the session
    try:
        sb_user = session.get("user") or {}
        user_id = UUID(sb_user["id"])
    except Exception as e:
        logger.error(f"Could not extract user UUID from Supabase session: {e}")
        raise HTTPException(status_code=500, detail="Authentication error. Please try again.")

    access_token = session.get("access_token", "")
    refresh_token = session.get("refresh_token", "")

    # 3. Upsert into local users table
    #    Use INSERT ... ON CONFLICT DO NOTHING for concurrency safety.
    is_new_user = False
    result = await db.execute(select(User).where(User.id == user_id))
    existing_user = result.scalars().first()

    if not existing_user:
        is_new_user = True
        new_user = User(id=user_id, email=email)
        db.add(new_user)

        # Assign STUDENT role if not already present
        new_role = UserRole(user_id=user_id, role="STUDENT")
        db.add(new_role)

        try:
            await db.commit()
        except Exception as e:
            # Race condition: another request created the user in between.
            # Roll back and treat as existing user.
            await db.rollback()
            logger.warning(f"Race condition creating local user {email}: {e}")
            is_new_user = False
    else:
        # Existing user — check that STUDENT role exists (don't double-insert)
        role_result = await db.execute(
            select(UserRole).where(
                UserRole.user_id == user_id,
                UserRole.role == "STUDENT",
            )
        )
        if not role_result.scalars().first():
            db.add(UserRole(user_id=user_id, role="STUDENT"))
            await db.commit()

    if is_new_user:
        signup_temp_token = create_temporary_token(email, "signup_verified", expires_minutes=15)
        return {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "is_new_user": True,
            "signup_temp_token": signup_temp_token,
        }

    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "is_new_user": False,
    }


# ---------------------------------------------------------------------------
# Step 3 (Signup) — Set password after OTP verified
# ---------------------------------------------------------------------------

@router.post("/set-password", status_code=200)
async def set_password(payload: SetPasswordRequest, db: AsyncSession = Depends(get_db)):
    """
    Step 3 of signup — Accepts the temp token from verify-otp and a chosen password.
    Sets password on Supabase, signs in, and returns real session tokens.
    """
    # 1. Verify the signup temp token → recover email
    try:
        email = verify_temporary_token(payload.signup_temp_token, "signup_verified")
    except Exception as e:
        logger.warning(f"set-password: invalid temp token — {e}")
        raise HTTPException(status_code=401, detail="Invalid or expired signup token. Please restart signup.")

    # 2. Set password via admin API (user already exists in Supabase from OTP step)
    try:
        admin_update_user_password(email, payload.password)
    except Exception as e:
        logger.error(f"set-password: failed to update password for {email}: {e}")
        raise HTTPException(status_code=500, detail="Failed to set password. Please try again.")

    # 3. Sign in with the new password to obtain real session tokens
    try:
        session = sign_in_with_password(email, payload.password)
    except Exception as e:
        logger.error(f"set-password: sign-in failed after password set for {email}: {e}")
        raise HTTPException(status_code=500, detail="Password set but sign-in failed. Please use the login page.")

    return {
        "access_token": session.get("access_token", ""),
        "refresh_token": session.get("refresh_token", ""),
    }


# ---------------------------------------------------------------------------
# Direct Signup — email + password, no OTP (demo / interview mode)
# OTP signup flow is preserved above and can be re-enabled any time.
# ---------------------------------------------------------------------------

@router.post("/signup", status_code=200)
@limiter.limit("10/hour")
async def signup(request: Request, payload: SignupRequest, db: AsyncSession = Depends(get_db)):
    """
    Create a new account with just email + password.
    Uses Supabase admin API so no email confirmation is required.
    """
    email = payload.email  # already normalised by validator
    _assert_kgp_email(email)

    # 1. Create user in Supabase (email_confirm=True bypasses email verification)
    try:
        admin_create_user(email, payload.password)
    except Exception as e:
        err_str = str(e).lower()
        if "already registered" in err_str or "already exists" in err_str or "duplicate" in err_str or "email_exists" in err_str or "already been registered" in err_str:
            raise HTTPException(status_code=409, detail="An account with this email already exists. Please sign in.")
        logger.error(f"signup: failed to create user {email}: {e}")
        raise HTTPException(status_code=500, detail="Failed to create account. Please try again.")

    # 2. Sign in immediately to get a real session
    try:
        session = sign_in_with_password(email, payload.password)
    except Exception as e:
        logger.error(f"signup: sign-in failed right after creation for {email}: {e}")
        raise HTTPException(status_code=500, detail="Account created but sign-in failed. Please use Sign In.")

    try:
        sb_user = session.get("user") or {}
        user_id = UUID(sb_user["id"])
    except Exception as e:
        logger.error(f"signup: could not extract UUID for {email}: {e}")
        raise HTTPException(status_code=500, detail="Authentication error. Please try again.")

    access_token = session.get("access_token", "")
    refresh_token = session.get("refresh_token", "")

    # 3. Upsert into local DB
    result = await db.execute(select(User).where(User.id == user_id))
    if not result.scalars().first():
        db.add(User(id=user_id, email=email))
        db.add(UserRole(user_id=user_id, role="STUDENT"))
        try:
            await db.commit()
        except Exception as e:
            await db.rollback()
            logger.warning(f"signup: race condition on upsert for {email}: {e}")

    return {"access_token": access_token, "refresh_token": refresh_token}


# ---------------------------------------------------------------------------
# Login — returning users (email + password)
# ---------------------------------------------------------------------------

@router.post("/login", status_code=200)
@limiter.limit("10/hour")
async def login(request: Request, payload: LoginRequest, db: AsyncSession = Depends(get_db)):
    """
    Login for returning users who already have a password set.
    Returns access_token and refresh_token.
    """
    email = payload.email  # already normalised by validator
    _assert_kgp_email(email)

    # 1. Sign in with Supabase
    try:
        session = sign_in_with_password(email, payload.password)
    except Exception as e:
        logger.warning(f"Login failed for {email}: {e}")
        raise HTTPException(status_code=401, detail="Invalid email or password.")

    # 2. Extract the Supabase user UUID
    try:
        sb_user = session.get("user") or {}
        user_id = UUID(sb_user["id"])
    except Exception as e:
        logger.error(f"Could not extract UUID from login session for {email}: {e}")
        raise HTTPException(status_code=500, detail="Authentication error. Please try again.")

    access_token = session.get("access_token", "")
    refresh_token = session.get("refresh_token", "")

    # 3. Upsert into local DB (same logic as verify-otp)
    result = await db.execute(select(User).where(User.id == user_id))
    existing_user = result.scalars().first()

    if not existing_user:
        new_user = User(id=user_id, email=email)
        db.add(new_user)
        db.add(UserRole(user_id=user_id, role="STUDENT"))
        try:
            await db.commit()
        except Exception as e:
            await db.rollback()
            logger.warning(f"Race condition on login upsert for {email}: {e}")
    else:
        role_result = await db.execute(
            select(UserRole).where(
                UserRole.user_id == user_id,
                UserRole.role == "STUDENT",
            )
        )
        if not role_result.scalars().first():
            db.add(UserRole(user_id=user_id, role="STUDENT"))
            await db.commit()

    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
    }
