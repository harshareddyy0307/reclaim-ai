"""Authentication endpoints supporting Firebase Auth and local credentialed sessions."""

from __future__ import annotations

import hmac
import html
import json
import secrets
import uuid
from datetime import timedelta
from typing import Optional

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request, Response, status
from fastapi.responses import HTMLResponse, RedirectResponse

from app.config import Settings
from app.dependencies import (
    enforce_csrf,
    enforce_rate_limit,
    get_app_settings,
    get_current_user,
    get_repo,
)
from app.models.schemas import FirebaseSessionRequest, LocalLoginRequest, UserOut
from app.security import (
    generate_session_token,
    hash_password,
    hash_token,
    sanitize_text,
    utc_iso,
    utc_now,
    validate_return_to,
    verify_password,
)
from app.storage.base import Repository

router = APIRouter(prefix="/auth", tags=["auth"])

_CSRF_FORM_COOKIE = "reclaim_login_csrf"
_firebase_app = None


def _get_firebase_auth(settings: Settings):
    global _firebase_app
    import firebase_admin
    from firebase_admin import auth as fb_auth

    if _firebase_app is None:
        opts = {"projectId": settings.firebase_project_id} if settings.firebase_project_id else None
        try:
            _firebase_app = firebase_admin.get_app()
        except ValueError:
            _firebase_app = firebase_admin.initialize_app(options=opts)
    return fb_auth


def _issue_session_cookie(
    response: Response,
    user_record: dict,
    repo: Repository,
    settings: Settings,
) -> None:
    raw_token = generate_session_token()
    now_dt = utc_now()
    expires_dt = now_dt + timedelta(seconds=settings.session_ttl_seconds)
    repo.create_session(
        {
            "token_hash": hash_token(raw_token, settings.secret_key),
            "user_id": user_record["id"],
            "expires_at": utc_iso(expires_dt),
            "created_at": utc_iso(now_dt),
        }
    )
    response.set_cookie(
        key=settings.session_cookie_name,
        value=raw_token,
        max_age=settings.session_ttl_seconds,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        path="/",
    )


def _user_out(user: dict, repo: Repository, settings: Settings) -> UserOut:
    org_id = user.get("org_id", settings.default_org_id)
    org = repo.get_organization(org_id)
    return UserOut(
        id=user["id"],
        name=user["name"],
        email=user["email"],
        role="admin" if user["role"] == "admin" else "user",
        orgId=org_id,
        orgName=org["name"] if org else settings.default_org_name,
        privacyConsentVersion=user.get("privacy_consent_version"),
        privacyConsentAt=user.get("privacy_consent_at"),
    )


def _seed_local_dev_users(repo: Repository, settings: Settings) -> None:
    """Seed local test/dev organizations, locations, and member/admin accounts when allowed."""
    if not settings.allow_local_dev_accounts or settings.environment == "production":
        return
    repo.ensure_organization(
        {
            "id": settings.default_org_id,
            "slug": "default",
            "name": settings.default_org_name,
            "retention_days": settings.default_retention_days,
            "privacy_policy_version": settings.privacy_policy_version,
            "created_at": utc_iso(),
        }
    )
    if not repo.list_locations(settings.default_org_id, active_only=False):
        for idx, (campus, building, desk) in enumerate(
            [
                ("North campus", "Library", "Main desk, ground floor"),
                ("Main campus", "Student Union", "Security & Lost Property desk"),
                ("South campus", "Science Hall", "Reception desk"),
            ]
        ):
            repo.create_location(
                {
                    "id": f"loc-default-{idx + 1}",
                    "org_id": settings.default_org_id,
                    "campus": campus,
                    "building": building,
                    "desk_instructions": desk,
                    "active": True,
                    "created_at": utc_iso(),
                }
            )
    defaults = [
        (
            "user-avery",
            "Avery Lane",
            "avery@reclaim.local",
            "user",
            "ReclaimMember#2026",
        ),
        (
            "user-jordan",
            "Jordan Patel",
            "jordan@reclaim.local",
            "user",
            "ReclaimFinder#2026",
        ),
        (
            "admin-morgan",
            "Morgan Vance",
            "admin@reclaim.local",
            "admin",
            "ReclaimAdmin#2026",
        ),
    ]
    for uid, name, email, role, pw in defaults:
        if not repo.get_user(uid):
            repo.upsert_user(
                {
                    "id": uid,
                    "org_id": settings.default_org_id,
                    "name": name,
                    "email": email,
                    "role": role,
                    "password_hash": hash_password(pw),
                    "auth_provider": "local",
                    "privacy_consent_version": settings.privacy_policy_version,
                    "privacy_consent_at": utc_iso(),
                    "created_at": utc_iso(),
                }
            )


@router.get("/login", response_class=HTMLResponse)
def login_page(
    request: Request,
    returnTo: str = Query(default="/app"),
    settings: Settings = Depends(get_app_settings),
    repo: Repository = Depends(get_repo),
) -> HTMLResponse:
    """Render accessible server-hosted sign-in page (Firebase Auth or local credentials)."""
    safe_target = validate_return_to(returnTo, "/app")
    csrf_token = secrets.token_urlsafe(24)

    if settings.auth_mode == "firebase" and settings.firebase_web_api_key:
        script_nonce = secrets.token_urlsafe(16)
        fb_config = {
            "apiKey": settings.firebase_web_api_key,
            "authDomain": settings.firebase_auth_domain or f"{settings.firebase_project_id}.firebaseapp.com",
            "projectId": settings.firebase_project_id,
        }
        fb_config_json = json.dumps(fb_config).replace("<", "\\u003c")
        safe_target_json = json.dumps(safe_target).replace("<", "\\u003c")
        html_body = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Sign in · ReclaimAI</title>
  <style>
    body{{margin:0;min-height:100vh;display:grid;place-items:center;font-family:system-ui,sans-serif;background:#080d19;color:#eef2ff;padding:1rem}}
    .card{{max-width:420px;width:100%;background:#111a2e;border:1px solid #243252;border-radius:16px;padding:1.75rem}}
    h1{{margin:0 0 .5rem;font-size:1.5rem}} p{{color:#b6c2e2;line-height:1.5}}
    label{{display:block;margin-top:1rem;font-size:.9rem}}
    input{{width:100%;box-sizing:border-box;margin-top:.35rem;padding:.7rem;border-radius:10px;border:1px solid #32446e;background:#0a1120;color:#fff}}
    button{{width:100%;margin-top:1rem;padding:.75rem 1rem;border:0;border-radius:10px;font-weight:600;cursor:pointer;background:#6555de;color:#fff}}
    button.sec{{background:#1c2947;border:1px solid #32446e}}
    .err{{color:#fca5a5;margin-top:.75rem;min-height:1.25rem}}
  </style>
</head>
<body>
  <main class="card">
    <h1>Sign in to ReclaimAI</h1>
    <p>Authenticate with Firebase to access your reports, matches, and secure recoveries.</p>
    <button id="google-btn" type="button">Continue with Google</button>
    <form id="email-form">
      <label>Email <input id="email" type="email" required autocomplete="email" /></label>
      <label>Password <input id="password" type="password" required autocomplete="current-password" /></label>
      <button class="sec" type="submit">Sign in with email</button>
    </form>
    <div id="err" class="err" role="alert"></div>
  </main>
  <script type="module" nonce="{script_nonce}">
    import {{ initializeApp }} from "https://www.gstatic.com/firebasejs/11.0.2/firebase-app.js";
    import {{ getAuth, GoogleAuthProvider, signInWithPopup, signInWithEmailAndPassword }} from "https://www.gstatic.com/firebasejs/11.0.2/firebase-auth.js";
    const app = initializeApp({fb_config_json});
    const auth = getAuth(app);
    const err = document.getElementById("err");
    async function exchange(user) {{
      const idToken = await user.getIdToken();
      const res = await fetch("/api/auth/firebase", {{
        method: "POST",
        headers: {{ "Content-Type": "application/json", "X-Reclaim-Request": "1" }},
        body: JSON.stringify({{ idToken, returnTo: {safe_target_json} }}),
      }});
      if (!res.ok) {{
        const data = await res.json().catch(() => ({{}}));
        throw new Error(data?.error?.message || "Authentication failed.");
      }}
      const out = await res.json();
      window.location.assign(out.redirectTo || "/app");
    }}
    document.getElementById("google-btn").addEventListener("click", async () => {{
      err.textContent = "";
      try {{ const cred = await signInWithPopup(auth, new GoogleAuthProvider()); await exchange(cred.user); }}
      catch (e) {{ err.textContent = e.message || "Google sign-in failed."; }}
    }});
    document.getElementById("email-form").addEventListener("submit", async (ev) => {{
      ev.preventDefault(); err.textContent = "";
      try {{
        const cred = await signInWithEmailAndPassword(auth, document.getElementById("email").value, document.getElementById("password").value);
        await exchange(cred.user);
      }} catch (e) {{ err.textContent = e.message || "Email sign-in failed."; }}
    }});
  </script>
</body>
</html>"""
        resp = HTMLResponse(html_body)
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["Content-Security-Policy"] = (
            f"default-src 'self'; style-src 'self' 'unsafe-inline'; "
            f"script-src 'self' 'nonce-{script_nonce}' https://www.gstatic.com/firebasejs/; "
            "connect-src 'self' https://*.googleapis.com https://*.firebaseio.com; "
            "frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
        )
        return resp

    _seed_local_dev_users(repo, settings)
    escaped_target = html.escape(safe_target, quote=True)
    dev_hint = (
        '<p class="hint">Local accounts: <code>avery@reclaim.local</code> / <code>ReclaimMember#2026</code> '
        'or <code>admin@reclaim.local</code> / <code>ReclaimAdmin#2026</code></p>'
        if settings.allow_local_dev_accounts and settings.environment != "production"
        else ""
    )
    html_body = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Sign in · ReclaimAI</title>
  <style>
    body{{margin:0;min-height:100vh;display:grid;place-items:center;font-family:system-ui,sans-serif;background:#080d19;color:#eef2ff;padding:1rem}}
    .card{{max-width:420px;width:100%;background:#111a2e;border:1px solid #243252;border-radius:16px;padding:1.75rem}}
    h1{{margin:0 0 .5rem;font-size:1.5rem}} p{{color:#b6c2e2;line-height:1.5;font-size:.95rem}}
    .hint{{font-size:.82rem;background:#0a1120;border:1px solid #243252;padding:.75rem;border-radius:10px}}
    label{{display:block;margin-top:1rem;font-size:.9rem}}
    input{{width:100%;box-sizing:border-box;margin-top:.35rem;padding:.7rem;border-radius:10px;border:1px solid #32446e;background:#0a1120;color:#fff}}
    button{{width:100%;margin-top:1.15rem;padding:.75rem 1rem;border:0;border-radius:10px;font-weight:600;cursor:pointer;background:#6555de;color:#fff}}
    a{{color:#a5b4fc;display:inline-block;margin-top:1rem;font-size:.9rem}}
  </style>
</head>
<body>
  <main class="card">
    <h1>Sign in to ReclaimAI</h1>
    <p>Enter your account credentials to continue to ReclaimAI.</p>
    <form method="post" action="/api/auth/login">
      <input type="hidden" name="returnTo" value="{escaped_target}" />
      <input type="hidden" name="csrfToken" value="{csrf_token}" />
      <label>Email address
        <input type="email" name="email" required autocomplete="email" placeholder="you@example.edu" />
      </label>
      <label>Password
        <input type="password" name="password" required autocomplete="current-password" />
      </label>
      <button type="submit">Sign In</button>
    </form>
    {dev_hint}
    <a href="/browse">Browse public reports</a>
  </main>
</body>
</html>"""
    resp = HTMLResponse(html_body)
    resp.set_cookie(
        key=_CSRF_FORM_COOKIE,
        value=csrf_token,
        max_age=600,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/api/auth/login",
    )
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'none'; "
        "frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
    )
    return resp


@router.post("/login", dependencies=[Depends(enforce_rate_limit("auth_login", 20))])
def login_form_submit(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    returnTo: str = Form(default="/app"),
    csrfToken: str = Form(...),
    settings: Settings = Depends(get_app_settings),
    repo: Repository = Depends(get_repo),
):
    """Handle server-rendered local login form POST with double-submit CSRF protection."""
    cookie_csrf = request.cookies.get(_CSRF_FORM_COOKIE) or ""
    if not cookie_csrf or not hmac.compare_digest(cookie_csrf, csrfToken):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "csrf_invalid", "message": "Invalid login session token. Reload and try again."},
        )

    _seed_local_dev_users(repo, settings)
    user = repo.get_user_by_email(email)
    if not user or not user.get("password_hash") or not verify_password(password, user["password_hash"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "invalid_credentials", "message": "Invalid email or password."},
        )

    safe_target = validate_return_to(returnTo, "/admin" if user["role"] == "admin" else "/app")
    resp = RedirectResponse(url=safe_target, status_code=status.HTTP_303_SEE_OTHER)
    resp.delete_cookie(_CSRF_FORM_COOKIE, path="/api/auth/login")
    _issue_session_cookie(resp, user, repo, settings)
    return resp


@router.post(
    "/local",
    response_model=UserOut,
    dependencies=[Depends(enforce_csrf), Depends(enforce_rate_limit("auth_local", use_auth_limit=True))],
)
def local_login_json(
    payload: LocalLoginRequest,
    response: Response,
    settings: Settings = Depends(get_app_settings),
    repo: Repository = Depends(get_repo),
) -> UserOut:
    """Credentialed JSON login endpoint for local development and automated integration tests."""
    if settings.auth_mode != "local" and settings.environment == "production":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "auth_mode_disabled", "message": "Local password login is disabled in production."},
        )

    _seed_local_dev_users(repo, settings)
    user = repo.get_user_by_email(payload.email)
    if not user or not user.get("password_hash") or not verify_password(payload.password, user["password_hash"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "invalid_credentials", "message": "Invalid email or password."},
        )

    _issue_session_cookie(response, user, repo, settings)
    return _user_out(user, repo, settings)


@router.post(
    "/register",
    response_model=UserOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(enforce_csrf), Depends(enforce_rate_limit("auth_register", 10))],
)
def register_local_user(
    name: str = Form(...),
    email: str = Form(...),
    password: str = Form(...),
    orgId: str = Form(default=""),
    privacyConsent: str = Form(default="true"),
    response: Response = None,  # type: ignore[assignment]
    settings: Settings = Depends(get_app_settings),
    repo: Repository = Depends(get_repo),
) -> UserOut:
    """Register a standard member account in local mode (always assigns 'user' role)."""
    if settings.auth_mode != "local":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "registration_disabled", "message": "Use Firebase Authentication to sign up."},
        )
    clean_name = sanitize_text(name, 100)
    clean_email = email.strip().lower()
    if len(clean_name) < 2 or "@" not in clean_email or len(password) < 8:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "validation_failed", "message": "Provide valid name, email, and 8+ character password."},
        )
    if privacyConsent.lower() not in ("true", "1", "yes", "on"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "consent_required", "message": "Accept the privacy policy to register."},
        )
    if repo.get_user_by_email(clean_email):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "email_exists", "message": "An account with this email already exists."},
        )
    target_org_id = orgId.strip() or settings.default_org_id
    if not repo.get_organization(target_org_id):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "invalid_org", "message": "Selected organization does not exist."},
        )
    role = "admin" if clean_email in settings.admin_email_set else "user"
    now = utc_iso()
    user = repo.upsert_user(
        {
            "id": f"user-{uuid.uuid4().hex[:12]}",
            "org_id": target_org_id,
            "name": clean_name,
            "email": clean_email,
            "role": role,
            "password_hash": hash_password(password),
            "auth_provider": "local",
            "privacy_consent_version": settings.privacy_policy_version,
            "privacy_consent_at": now,
            "created_at": now,
        }
    )
    _issue_session_cookie(response, user, repo, settings)
    return _user_out(user, repo, settings)


@router.post(
    "/firebase",
    dependencies=[Depends(enforce_csrf), Depends(enforce_rate_limit("auth_firebase", 20))],
)
def firebase_session_exchange(
    payload: FirebaseSessionRequest,
    response: Response,
    settings: Settings = Depends(get_app_settings),
    repo: Repository = Depends(get_repo),
) -> dict:
    """Verify a Firebase ID token server-side and issue an HttpOnly session cookie."""
    fb_auth = _get_firebase_auth(settings)
    try:
        decoded = fb_auth.verify_id_token(payload.idToken, check_revoked=True)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "invalid_firebase_token", "message": "Firebase ID token verification failed."},
        ) from exc

    uid = str(decoded.get("uid") or "")
    email = str(decoded.get("email") or "").strip().lower()
    if not uid or not email:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "incomplete_identity", "message": "Verified account must include an email address."},
        )
    display_name = sanitize_text(str(decoded.get("name") or email.split("@")[0]), 100) or "Member"

    # Server-enforced role & organization resolution
    existing = repo.get_user(uid)
    is_admin = bool(decoded.get("admin") is True or decoded.get("role") == "admin" or email in settings.admin_email_set)
    role = "admin" if is_admin or (existing and existing.get("role") == "admin") else "user"
    org_id = str(decoded.get("org_id") or (existing.get("org_id") if existing else "") or settings.default_org_id)
    if not repo.get_organization(org_id):
        org_id = settings.default_org_id

    user = repo.upsert_user(
        {
            "id": uid,
            "org_id": org_id,
            "name": display_name,
            "email": email,
            "role": role,
            "auth_provider": "firebase",
            "created_at": existing["created_at"] if existing else utc_iso(),
        }
    )
    _issue_session_cookie(response, user, repo, settings)
    return {
        "user": _user_out(user, repo, settings).model_dump(),
        "redirectTo": validate_return_to(payload.returnTo, "/admin" if role == "admin" else "/app"),
    }


@router.get("/me", response_model=UserOut)
def get_me(user: UserOut = Depends(get_current_user)) -> UserOut:
    """Return authenticated user profile."""
    return user


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(enforce_csrf)])
def logout(
    request: Request,
    response: Response,
    settings: Settings = Depends(get_app_settings),
    repo: Repository = Depends(get_repo),
) -> Response:
    """Invalidate server session and clear session cookie."""
    raw_token = request.cookies.get(settings.session_cookie_name)
    if raw_token:
        repo.delete_session(hash_token(raw_token, settings.secret_key))
    resp = Response(status_code=status.HTTP_204_NO_CONTENT)
    resp.delete_cookie(settings.session_cookie_name, path="/")
    return resp
