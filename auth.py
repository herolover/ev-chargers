"""Google sign-in (OpenID Connect, authorization code flow with PKCE) and login sessions.

Flow: /auth/login redirects to Google -> Google redirects back to /auth/callback with a
code -> the server exchanges it directly with Google for an ID token -> a session is
created and its random token is set as an HttpOnly cookie.
"""
import base64
import hashlib
import hmac
import json
import secrets
import time
import urllib.parse
import urllib.request

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_ISSUERS = {"accounts.google.com", "https://accounts.google.com"}
SESSION_SECONDS = 180 * 24 * 3600


class AuthError(Exception):
    """Login failed; the message is safe to show to the user."""


class GoogleAuth:
    def __init__(self, db, client_id, client_secret, public_url, allowed_emails=()):
        self.db = db
        self.client_id, self.client_secret = client_id, client_secret
        self.redirect_uri = public_url.rstrip("/") + "/auth/callback"
        self.allowed_emails = {e.strip().lower() for e in allowed_emails if e.strip()}

    # ---- Login ----------------------------------------------------------------

    def start_login(self):
        """Returns (Google URL to redirect to, value for the short-lived login cookie)."""
        state, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(48)
        challenge = _b64url(hashlib.sha256(verifier.encode()).digest())
        query = urllib.parse.urlencode({
            "client_id": self.client_id,
            "redirect_uri": self.redirect_uri,
            "response_type": "code",
            "scope": "openid email profile",
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "prompt": "select_account",
        })
        return f"{GOOGLE_AUTH_URL}?{query}", f"{state}.{verifier}"

    def finish_login(self, query, login_cookie):
        """Handles Google's redirect. Returns a new session token. Raises AuthError."""
        params = urllib.parse.parse_qs(query)
        if "error" in params:
            raise AuthError("Sign-in was cancelled")
        state, _, verifier = (login_cookie or "").partition(".")
        returned_state = params.get("state", [""])[0]
        if not (state and verifier and hmac.compare_digest(state, returned_state)):
            raise AuthError("Sign-in expired, please try again")  # also blocks forged callbacks
        claims = self._exchange_code(params.get("code", [""])[0], verifier)
        return self._create_session(self._upsert_user(claims))

    def _exchange_code(self, code, verifier):
        body = urllib.parse.urlencode({
            "code": code,
            "client_id": self.client_id,
            "client_secret": self.client_secret,
            "redirect_uri": self.redirect_uri,
            "grant_type": "authorization_code",
            "code_verifier": verifier,
        }).encode()
        try:
            with urllib.request.urlopen(GOOGLE_TOKEN_URL, data=body, timeout=15) as res:
                id_token = json.load(res)["id_token"]
        except (OSError, KeyError, ValueError) as err:
            raise AuthError("Google sign-in failed, please try again") from err
        # The token comes straight from Google over HTTPS, so its signature needn't be re-checked
        # (OpenID Connect Core 3.1.3.7); the claims below still are.
        return self._check_claims(_jwt_payload(id_token))

    def _check_claims(self, claims):
        if claims.get("iss") not in GOOGLE_ISSUERS or claims.get("aud") != self.client_id:
            raise AuthError("Google sign-in failed, please try again")
        if claims.get("exp", 0) < time.time():
            raise AuthError("Sign-in expired, please try again")
        email = (claims.get("email") or "").lower()
        if not claims.get("email_verified") or not email:
            raise AuthError("Your Google account has no verified email")
        if self.allowed_emails and email not in self.allowed_emails:
            raise AuthError(f"{email} isn't allowed to sign in here")
        return claims

    # ---- Users and sessions -----------------------------------------------------

    def _upsert_user(self, claims):
        with self.db.connect() as conn:
            conn.execute(
                "INSERT INTO users (google_sub, email, name, created_at) VALUES (?, ?, ?, ?)"
                " ON CONFLICT(google_sub) DO UPDATE SET email = excluded.email, name = excluded.name",
                (claims["sub"], claims["email"].lower(), claims.get("name"), int(time.time())),
            )
            return conn.execute("SELECT id FROM users WHERE google_sub = ?", (claims["sub"],)).fetchone()["id"]

    def _create_session(self, user_id):
        token = secrets.token_urlsafe(32)
        now = int(time.time())
        with self.db.connect() as conn:
            conn.execute("DELETE FROM sessions WHERE expires_at < ?", (now,))
            conn.execute("INSERT INTO sessions VALUES (?, ?, ?)", (_hash(token), user_id, now + SESSION_SECONDS))
        return token

    def user_for_session(self, token):
        """Returns the signed-in user {id, email, name}, or None."""
        if not token:
            return None
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT users.id, users.email, users.name FROM sessions JOIN users ON users.id = sessions.user_id"
                " WHERE sessions.token_hash = ? AND sessions.expires_at > ?",
                (_hash(token), int(time.time())),
            ).fetchone()
        return dict(row) if row else None

    def end_session(self, token):
        if token:
            with self.db.connect() as conn:
                conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_hash(token),))


def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def _b64url(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _jwt_payload(token):
    try:
        payload = token.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (IndexError, ValueError) as err:
        raise AuthError("Google sign-in failed, please try again") from err
