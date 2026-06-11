"""Optional per-user model filtering.

DESIGN GOALS (important):
- OFF by default. If no model in config/app.json has an `allowed_groups` list,
  this module does NOTHING: no group lookups, no extra API calls, no overhead.
  A normal deployment behaves exactly as if this file didn't exist.
- FAIL-OPEN. If a model IS restricted but we cannot determine the user's groups
  for any reason (user authorization not enabled, SCIM call fails, etc.), we
  treat the model as ALLOWED. A misconfiguration can never lock people out or
  break a deploy, the worst case is a restriction silently not applying.

How restriction works when you opt in:
  Add `"allowed_groups": ["bi-team", "exec"]` to a model in config/app.json.
  That model is then shown/usable only to users in one of those workspace groups.
  For this to actually enforce, the app must be able to read the user's groups,
  which requires user authorization to be enabled on the app (so the user's
  token is forwarded). See DEPLOY.md.
"""

from __future__ import annotations

import logging
import os
import time

import httpx
from fastapi import Request

logger = logging.getLogger(__name__)

# Small per-process cache of email -> (timestamp, groups) to avoid a SCIM call
# on every request. Only used when at least one model is restricted.
_GROUP_CACHE: dict[str, tuple[float, set[str]]] = {}
_CACHE_TTL_S = 300.0


def any_restricted(models: list[dict]) -> bool:
  """True if any model declares allowed_groups. If False, do nothing."""
  return any(m.get('allowed_groups') for m in models)


def _user_token(request: Request) -> str | None:
  return request.headers.get('x-forwarded-access-token') or request.headers.get(
    'X-Forwarded-Access-Token'
  )


def get_user_groups(request: Request) -> set[str] | None:
  """Best-effort: the user's workspace group names. None => undeterminable (fail open)."""
  token = _user_token(request)
  if not token:
    return None  # user authorization not enabled -> fail open
  host = os.environ.get('DATABRICKS_HOST', '').rstrip('/')
  if not host:
    return None
  email = request.headers.get('x-forwarded-email', '') or ''
  now = time.time()
  hit = _GROUP_CACHE.get(email)
  if hit and now - hit[0] < _CACHE_TTL_S:
    return hit[1]
  try:
    with httpx.Client(timeout=httpx.Timeout(10, connect=5)) as client:
      r = client.get(
        f'{host}/api/2.0/preview/scim/v2/Me',
        headers={'Authorization': f'Bearer {token}'},
      )
      if r.status_code != 200:
        return None
      groups = {
        (g.get('display') or '').strip()
        for g in (r.json().get('groups') or [])
        if g.get('display')
      }
  except Exception as e:
    logger.warning(f'group lookup failed (failing open): {e}')
    return None
  _GROUP_CACHE[email] = (now, groups)
  return groups


def allowed(model: dict, groups: set[str] | None) -> bool:
  """Is this model allowed for a user with these groups? Fail-open."""
  ag = model.get('allowed_groups')
  if not ag:
    return True  # unrestricted
  if groups is None:
    return True  # can't determine -> fail open
  return any(g in groups for g in ag)


def filter_models(models: list[dict], request: Request) -> list[dict]:
  """Return the models this user may see. No-op (zero overhead) if none are restricted."""
  if not any_restricted(models):
    return models
  groups = get_user_groups(request)
  return [m for m in models if allowed(m, groups)]
