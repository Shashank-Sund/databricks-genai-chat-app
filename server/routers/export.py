"""POST /api/export - turn a piece of text/markdown into a downloadable file.

This is the capability the AI Playground does not have: take an answer the
model produced and hand the user a real Word/PDF/Markdown file. The file is
also saved to the UC exports Volume for a record.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from ..services import export_service
from ..services.credentials import get_creds

logger = logging.getLogger(__name__)
router = APIRouter()


class ExportRequest(BaseModel):
  content: str = Field(min_length=1)
  format: str = 'docx'  # 'docx' | 'pdf' | 'md'
  title: str = 'document'


@router.post('/export')
async def export(request: Request, body: ExportRequest):
  """Build the requested file, save a copy to the Volume, and stream it back."""
  fmt = body.format if body.format in ('docx', 'pdf', 'md') else 'docx'
  try:
    data, filename, mime = export_service.build_export(
      content=body.content, fmt=fmt, title=body.title
    )
  except Exception as e:
    logger.exception('export build failed')
    return Response(content=f'Export failed: {e}', status_code=500)

  # Best-effort save to the UC exports Volume (download still works if this fails).
  try:
    creds = get_creds(request)
    await export_service.save_to_volume(
      host=creds.host, token=creds.token, filename=filename, data=data
    )
  except Exception as e:
    logger.warning(f'export volume save skipped: {e}')

  return Response(
    content=data,
    media_type=mime,
    headers={'Content-Disposition': f'attachment; filename="{filename}"'},
  )
