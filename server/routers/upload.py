"""POST /api/upload - upload a document (up to ~100 pages), analyze it, return the analysis.

Flow:
  1. Save the uploaded file to the UC `uploads` Volume.
  2. Parse it with ai_parse_document (serverless SQL).
  3. Feed the text to the chosen large-context model with the user's instruction
     (default: a structured analysis/summary).
  4. Return the analysis text, which the user can then send to /api/export to get
     a Word/PDF file.

We cap the text we send to the model to stay within context limits; 100 pages of
typical text fits comfortably in a large-context model like Claude.
"""

from __future__ import annotations

import logging
import os

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile

from ..config_loader import config_loader
from ..services.doc_parse import flatten_for_prompt, parse_pdf_in_volume
from ..services.credentials import get_creds
from ..services.model_client import _endpoint_for, complete, list_models
from ..services.rbac_simple import get_principal

logger = logging.getLogger(__name__)
router = APIRouter()

# 100 pages of text is well within a large-context model. Cap chars as a guard.
MAX_PROMPT_CHARS = 350_000


def _max_bytes() -> int:
  mb = config_loader.app_config.get('upload', {}).get('max_mb', 50)
  return int(mb) * 1024 * 1024


def _uploads_path(user_email: str, filename: str) -> str:
  cat = os.environ.get('CATALOG', 'genai_chat')
  sch = os.environ.get('SCHEMA', 'app')
  vol = os.environ.get('UPLOADS_VOLUME', 'uploads')
  seg = user_email.replace('@', '_at_').replace('.', '_')
  safe = ''.join(c if c.isalnum() or c in '._-' else '_' for c in filename)[:200] or 'upload.pdf'
  return f'/Volumes/{cat}/{sch}/{vol}/{seg}/{safe}'


@router.post('/upload')
async def upload(
  request: Request,
  file: UploadFile = File(...),
  prompt: str = Form('Analyze this document. Give a clear, structured summary with key points, risks, and any action items.'),
  model_id: str = Form('claude-sonnet'),
):
  """Upload + parse + analyze a document; return the analysis text."""
  principal = get_principal(request)
  creds = get_creds(request)

  if not file.filename or not file.filename.lower().endswith('.pdf'):
    raise HTTPException(400, 'Please upload a PDF.')
  data = await file.read()
  if not data:
    raise HTTPException(400, 'File is empty.')
  if len(data) > _max_bytes():
    raise HTTPException(400, f'File exceeds {_max_bytes() // (1024 * 1024)} MB.')

  # 1. Save to the uploads Volume
  vpath = _uploads_path(principal.email, file.filename)
  put_url = f'{creds.host.rstrip("/")}/api/2.0/fs/files{vpath}'
  import httpx

  async with httpx.AsyncClient(timeout=httpx.Timeout(120, connect=10)) as client:
    r = await client.put(
      put_url, params={'overwrite': 'true'},
      headers={'Authorization': f'Bearer {creds.token}'}, content=data,
    )
    if r.status_code not in (200, 204):
      raise HTTPException(500, f'Upload to volume failed {r.status_code}: {r.text[:200]}')

  # 2. Parse
  try:
    parsed = await parse_pdf_in_volume(host=creds.host, token=creds.token, volume_path=vpath)
  except Exception as e:
    logger.exception('parse failed')
    raise HTTPException(500, f'Could not parse the document: {e}')

  text = flatten_for_prompt(parsed, max_chars=MAX_PROMPT_CHARS)

  # 3. Analyze with the chosen model
  models = list_models(config_loader.app_config)
  endpoint = _endpoint_for(model_id, models)
  user_msg = f'{prompt}\n\n----- DOCUMENT ({parsed.get("page_count", 0)} pages) -----\n{text}'
  try:
    analysis = await complete(
      host=creds.host, token=creds.token, endpoint=endpoint,
      system='You are an expert analyst. Be accurate and well-structured. Use clean markdown.',
      prompt=user_msg, max_tokens=4000,
    )
  except Exception as e:
    logger.exception('analysis failed')
    raise HTTPException(500, f'Analysis failed: {e}')

  return {
    'filename': file.filename,
    'page_count': parsed.get('page_count', 0),
    'analysis': analysis,
  }
