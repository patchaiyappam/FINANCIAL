# =============================================================================
# AUTH SERVICE — Handles user authentication via Supabase
# =============================================================================

import httpx
from functools import wraps

from flask import abort, make_response, request, jsonify, g

from supabase_client import supabase


def is_admin_user(uid: str) -> bool:
    """True only if this user id is listed in the server-only public.admins table.
    Clients can't read/write that table (RLS with no policies); only this backend
    can, using the service_role key."""
    if not uid:
        return False
    try:
        res = supabase.table('admins').select('user_id').eq('user_id', uid).limit(1).execute()
        return bool(res.data)
    except Exception:
        abort(make_response(jsonify(error="Cannot verify admin access right now. Please retry."), 503))


def admin_required(fn):
    """Decorator: allow only a signed-in Supabase user who is in public.admins.
    The client must send the user's Supabase session token as
    'Authorization: Bearer <access_token>'."""
    @wraps(fn)
    def wrapper(*args, **kwargs):
        uid = get_user_id(request)
        if not uid or not is_admin_user(uid):
            return jsonify({"error": "Admin authorization required."}), 401
        g.admin_id = uid
        return fn(*args, **kwargs)
    return wrapper


def get_user_id(request) -> str | None:
    """Extract user_id from Bearer token via Supabase Auth."""
    auth_header = request.headers.get("Authorization", "")
    if not auth_header or not auth_header.startswith("Bearer "):
        return None

    token = auth_header[7:].strip()
    if not token or any(c.isspace() for c in token):
        return None
    # Retry only the read-only identity check, never the underlying game action.
    for attempt in range(2):
        try:
            user_res = supabase.auth.get_user(token)
            return user_res.user.id if user_res and user_res.user else None
        except httpx.TransportError:
            if attempt == 0:
                continue
        except Exception as exc:
            if getattr(exc, 'status', None) in (400, 401, 403, 422):
                return None
        abort(make_response(jsonify(error="Cannot verify your session right now. Please retry."), 503))


def require_auth(request):
    """Returns user_id or raises a tuple (error_response, status_code)."""
    uid = get_user_id(request)
    if not uid:
        return None
    return uid
