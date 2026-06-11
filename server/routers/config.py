"""GET /api/config/app - returns a UI-safe view of config/app.json.

We intentionally do NOT return internal serving-endpoint names or persona
system prompts to the browser. The frontend only needs labels + ids to render
the model picker and persona dropdown; the backend maps ids -> endpoints and
ids -> system prompts server-side.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Request

from ..config_loader import config_loader
from ..services.model_access import filter_models
from ..services.rbac_simple import get_principal

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get('/me')
async def me(request: Request) -> dict:
  """Return the logged-in user's identity (from the Apps SSO header in prod)."""
  p = get_principal(request)
  return {'email': p.email, 'is_steward': getattr(p, 'is_steward', False)}


@router.get('/config/app')
async def get_app_config(request: Request) -> dict:
  """Return branding, model labels (filtered to what this user may use),
  persona labels, and upload limits."""
  cfg = config_loader.app_config
  visible_models = filter_models(cfg.get('models', []), request)
  return {
    'branding': cfg.get('branding', {}),
    'home': cfg.get('home', {}),
    'models': [{'id': m['id'], 'label': m['label']} for m in visible_models],
    'personas': [{'id': p['id'], 'label': p['label']} for p in cfg.get('personas', [])],
    'upload': cfg.get('upload', {'max_pages': 100, 'max_mb': 50}),
  }
