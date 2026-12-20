"""Short-lived GitHub App tokens for one repository. The private key stays on the service."""

import base64
import json
import time
import urllib.request
from datetime import datetime

from .inventory import _json
from .repo_store import require

API = "https://api.github.com"


def _part(value):
    data = value if type(value) is bytes else json.dumps(value, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(data).rstrip(b"=")


def assertion(app_id, pem, now=None):
    """RS256 app assertion, valid for nine minutes with one minute of clock tolerance."""
    from cryptography.hazmat.primitives.asymmetric.padding import PKCS1v15
    from cryptography.hazmat.primitives.hashes import SHA256
    from cryptography.hazmat.primitives.serialization import load_pem_private_key

    now = int(time.time() if now is None else now)
    claims = {"iat": now - 60, "exp": now + 540, "iss": str(app_id)}
    body = _part({"alg": "RS256", "typ": "JWT"}) + b"." + _part(claims)
    signature = load_pem_private_key(pem, None).sign(body, PKCS1v15(), SHA256())
    return (body + b"." + _part(signature)).decode()


def issuer(app_id, pem, *, api=API):
    """Return a function that exchanges an installation for one read-only repository token."""

    def issue(project, installation):
        owner, _, name = project.partition("/")
        require(owner and name and type(installation) is int, "repository_not_authorized")
        request = urllib.request.Request(
            f"{api}/app/installations/{installation}/access_tokens",
            json.dumps({"repositories": [name], "permissions": {"contents": "read"}}).encode(),
            {
                "Authorization": "Bearer " + assertion(app_id, pem),
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "Bisim-Control",
            },
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(request, timeout=15) as response:
                answer = _json(response.read(2**20))
        except OSError:
            # Also covers a refused or suspended installation.
            require(False, "repository_not_authorized")
        until = datetime.fromisoformat(answer["expires_at"].replace("Z", "+00:00")).timestamp()
        granted = [r["full_name"].lower() for r in answer.get("repositories", [])]
        scope = answer.get("permissions", {})
        # Refuse a broader grant than this job needs. Metadata is always included by GitHub.
        require(
            granted == [project.lower()]
            and scope.get("contents") == "read"
            and set(scope) <= {"contents", "metadata"}
            and time.time() < until <= time.time() + 3700,
            "unexpected_grant",
        )
        return {"token": answer["token"], "expires": until}

    return issue
