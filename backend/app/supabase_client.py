import httpx
import uuid
from supabase import create_client, Client
from app.core.config import settings

# ---------------------------------------------------------------------------
# Supabase native OTP helpers (passwordless auth)
# ---------------------------------------------------------------------------

async def request_otp_via_supabase(email: str) -> None:
    """
    Ask Supabase to generate and email a 6-digit OTP.
    Uses the anon key — this is a user-facing auth operation.
    create_user=True means Supabase will create the auth.users record on the
    first call, so the same endpoint handles both signup and login.
    """
    if not settings.SUPABASE_URL or not settings.SUPABASE_ANON_KEY:
        raise ValueError("SUPABASE_URL and SUPABASE_ANON_KEY must be set")

    url = f"{settings.SUPABASE_URL}/auth/v1/otp"
    headers = {
        "apikey": settings.SUPABASE_ANON_KEY,
        "Content-Type": "application/json",
    }
    payload = {
        "email": email,
        "create_user": True,
    }
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(url, headers=headers, json=payload)
    if resp.status_code not in (200, 204):
        raise Exception(f"Supabase OTP request failed ({resp.status_code}): {resp.text}")


async def verify_otp_via_supabase(email: str, token: str) -> dict:
    """
    Verify the OTP token with Supabase.
    Returns the full session dict (access_token, refresh_token, user …).
    """
    if not settings.SUPABASE_URL or not settings.SUPABASE_ANON_KEY:
        raise ValueError("SUPABASE_URL and SUPABASE_ANON_KEY must be set")

    url = f"{settings.SUPABASE_URL}/auth/v1/verify"
    headers = {
        "apikey": settings.SUPABASE_ANON_KEY,
        "Content-Type": "application/json",
    }
    payload = {
        "email": email,
        "token": token,
        "type": "email",
    }
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(url, headers=headers, json=payload)
    if resp.status_code != 200:
        raise Exception(f"OTP verification failed ({resp.status_code}): {resp.text}")
    return resp.json()

SUPABASE_URL = None
SUPABASE_KEY = None
supabase_client_instance: Client = None

def _load_credentials():
    """Load URL + KEY from settings. Does NOT create the supabase client.
    Safe to call from functions that use httpx directly."""
    global SUPABASE_URL, SUPABASE_KEY
    if SUPABASE_URL is None:
        SUPABASE_URL = settings.SUPABASE_URL
        SUPABASE_KEY = settings.SUPABASE_KEY

def _get_settings():
    """Load credentials AND create the supabase client instance.
    Only call this when the supabase SDK client is actually needed (e.g. storage)."""
    global supabase_client_instance
    _load_credentials()
    if supabase_client_instance is None and SUPABASE_URL and SUPABASE_KEY:
        supabase_client_instance = create_client(SUPABASE_URL, SUPABASE_KEY)

def admin_create_user(email: str, password: str) -> dict:
    """Create a new user in Supabase Auth via Admin API (bypasses email confirmation)."""
    _load_credentials()
    url = f"{SUPABASE_URL}/auth/v1/admin/users"
    headers = {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "Content-Type": "application/json",
    }
    data = {
        "email": email,
        "password": password,
        "email_confirm": True
    }
    with httpx.Client() as client:
        response = client.post(url, headers=headers, json=data)
    if response.status_code not in (200, 201):
        raise Exception(f"Failed to create user ({response.status_code}): {response.text}")
    return response.json()

def sign_in_with_password(email: str, password: str) -> dict:
    """Sign in user with email and password, returning tokens."""
    _load_credentials()
    url = f"{SUPABASE_URL}/auth/v1/token?grant_type=password"
    headers = {
        "apikey": SUPABASE_KEY,
        "Content-Type": "application/json",
    }
    data = {"email": email, "password": password}
    with httpx.Client() as client:
        response = client.post(url, headers=headers, json=data)
    if response.status_code != 200:
        raise Exception(f"Sign in failed ({response.status_code}): {response.text}")
    return response.json()

def admin_update_user_password(email: str, new_password: str) -> dict:
    """Update a user's password using the Admin API."""
    _load_credentials()
    # First, lookup the user by email
    url = f"{SUPABASE_URL}/auth/v1/admin/users"
    headers = {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
    }
    with httpx.Client() as client:
        response = client.get(url, headers=headers)
        if response.status_code != 200:
            raise Exception("Failed to list users")
        users = response.json().get("users", [])
        target_user = next((u for u in users if u.get("email") == email), None)
        if not target_user:
            raise Exception("User not found")
            
        uid = target_user["id"]
        
        # Update user
        update_url = f"{SUPABASE_URL}/auth/v1/admin/users/{uid}"
        update_data = {"password": new_password}
        update_resp = client.put(update_url, headers=headers, json=update_data)
        if update_resp.status_code != 200:
            raise Exception(f"Failed to update password ({update_resp.status_code}): {update_resp.text}")
        return update_resp.json()

def get_user_from_token(access_token: str) -> dict:
    """Validate a JWT token and return user data from Supabase."""
    _load_credentials()
    url = f"{SUPABASE_URL}/auth/v1/user"
    headers = {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {access_token}",
    }
    with httpx.Client() as client:
        response = client.get(url, headers=headers)
    if response.status_code != 200:
        raise Exception(f"Invalid token ({response.status_code})")
    return response.json()

BUCKET = "items"

async def upload_to_supabase(file_name: str, file_bytes: bytes, content_type: str) -> str:
    """Uploads a file to Supabase Storage and returns its public URL."""
    if not settings.SUPABASE_URL or not settings.SUPABASE_KEY:
        raise ValueError("SUPABASE_URL and SUPABASE_KEY must be set in .env")

    upload_url = f"{settings.SUPABASE_URL}/storage/v1/object/{BUCKET}/{file_name}"
    headers = {
        "Authorization": f"Bearer {settings.SUPABASE_KEY}",
        "Content-Type": content_type,
    }

    async with httpx.AsyncClient() as client:
        response = await client.post(upload_url, content=file_bytes, headers=headers)
        if response.status_code not in (200, 201):
            raise Exception(f"Supabase upload failed ({response.status_code}): {response.text}")

    public_url = f"{settings.SUPABASE_URL}/storage/v1/object/public/{BUCKET}/{file_name}"
    return public_url

def generate_presigned_url(file_name: str) -> dict:
    """Generates a presigned URL for direct upload from the frontend."""
    _get_settings()
    if not supabase_client_instance:
        raise ValueError("Supabase client is not initialized")
        
    file_ext = file_name.split(".")[-1] if "." in file_name else ""
    unique_name = f"{uuid.uuid4()}.{file_ext}" if file_ext else f"{uuid.uuid4()}"
    
    # Generate signed upload URL for 15 minutes (or default depending on SDK)
    # The SDK method returns a dict with 'path' and 'token'
    res = supabase_client_instance.storage.from_(BUCKET).create_signed_upload_url(unique_name)
    
    public_url = f"{SUPABASE_URL}/storage/v1/object/public/{BUCKET}/{res['path']}"
    
    return {
        "path": res["path"],
        "token": res["token"],
        "publicUrl": public_url
    }
