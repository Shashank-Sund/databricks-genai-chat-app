"""Turn a chat/document output into a downloadable file.

Supports Word (.docx), PDF (.pdf), and Markdown (.md). The model usually
returns markdown, so we do a light markdown parse (headings, bullets,
paragraphs) to produce a reasonably formatted document, not a wall of text.

Each export is also written to the UC `exports` Volume (best-effort) so there's
a saved copy, and the bytes are returned to the caller to stream as a browser
download.
"""

from __future__ import annotations

import io
import logging
import os
import re
from datetime import datetime, timezone

import httpx

logger = logging.getLogger(__name__)


def _exports_volume_path(filename: str) -> str:
  cat = os.environ.get('CATALOG', 'genai_chat')
  sch = os.environ.get('SCHEMA', 'app')
  vol = os.environ.get('EXPORTS_VOLUME', 'exports')
  return f'/Volumes/{cat}/{sch}/{vol}/{filename}'


def _md_lines(markdown: str):
  """Yield (kind, text) tuples from markdown: heading level, bullet, or para."""
  for raw in markdown.splitlines():
    line = raw.rstrip()
    if not line.strip():
      yield ('blank', '')
      continue
    h = re.match(r'^(#{1,3})\s+(.*)$', line)
    if h:
      yield (f'h{len(h.group(1))}', h.group(2).strip())
      continue
    b = re.match(r'^\s*[-*]\s+(.*)$', line)
    if b:
      yield ('bullet', b.group(1).strip())
      continue
    yield ('para', line.strip())


def build_docx(markdown: str, title: str) -> bytes:
  """Build a .docx from markdown using python-docx."""
  from docx import Document

  doc = Document()
  if title:
    doc.add_heading(title, level=0)
  for kind, text in _md_lines(markdown):
    # strip simple inline bold/italic markers for cleanliness
    text = re.sub(r'\*\*(.*?)\*\*', r'\1', text)
    text = re.sub(r'(?<!\*)\*(?!\*)(.*?)\*', r'\1', text)
    if kind == 'h1':
      doc.add_heading(text, level=1)
    elif kind == 'h2':
      doc.add_heading(text, level=2)
    elif kind == 'h3':
      doc.add_heading(text, level=3)
    elif kind == 'bullet':
      doc.add_paragraph(text, style='List Bullet')
    elif kind == 'para':
      doc.add_paragraph(text)
  bio = io.BytesIO()
  doc.save(bio)
  return bio.getvalue()


def build_pdf(markdown: str, title: str) -> bytes:
  """Build a basic .pdf from markdown using fpdf2 (pure-python, no system deps)."""
  from fpdf import FPDF
  from fpdf.enums import XPos, YPos

  pdf = FPDF()
  pdf.set_auto_page_break(auto=True, margin=15)
  pdf.add_page()
  w = pdf.epw  # effective page width (inside margins)

  def line(text: str, size: int, bold: bool, h: float):
    # Always start at the left margin with the full usable width so fpdf never
    # runs out of horizontal space.
    pdf.set_x(pdf.l_margin)
    pdf.set_font('Helvetica', 'B' if bold else '', size)
    pdf.multi_cell(w, h, text or ' ', new_x=XPos.LMARGIN, new_y=YPos.NEXT)

  if title:
    line(title, 16, True, 9)
    pdf.ln(2)
  for kind, text in _md_lines(markdown):
    text = re.sub(r'\*\*(.*?)\*\*', r'\1', text)
    text = re.sub(r'(?<!\*)\*(?!\*)(.*?)\*', r'\1', text)
    # fpdf core fonts are latin-1; drop chars it can't encode
    text = text.encode('latin-1', 'replace').decode('latin-1')
    if kind == 'blank':
      pdf.ln(3)
    elif kind == 'h1':
      line(text, 14, True, 8)
    elif kind == 'h2':
      line(text, 12, True, 7)
    elif kind == 'h3':
      line(text, 11, True, 7)
    elif kind == 'bullet':
      line(f'  -  {text}', 11, False, 6)
    else:
      line(text, 11, False, 6)
  return bytes(pdf.output())


def build_export(*, content: str, fmt: str, title: str) -> tuple[bytes, str, str]:
  """Return (bytes, filename, mime) for the requested format ('docx'|'pdf'|'md')."""
  safe_title = re.sub(r'[^A-Za-z0-9._-]+', '_', (title or 'document')).strip('_')[:60] or 'document'
  stamp = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')
  if fmt == 'docx':
    return build_docx(content, title), f'{safe_title}-{stamp}.docx', \
      'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
  if fmt == 'pdf':
    return build_pdf(content, title), f'{safe_title}-{stamp}.pdf', 'application/pdf'
  return content.encode('utf-8'), f'{safe_title}-{stamp}.md', 'text/markdown'


async def save_to_volume(*, host: str, token: str, filename: str, data: bytes) -> str | None:
  """Best-effort: write the exported file to the UC exports Volume. Returns path or None."""
  path = _exports_volume_path(filename)
  url = f'{host.rstrip("/")}/api/2.0/fs/files{path}'
  try:
    async with httpx.AsyncClient(timeout=httpx.Timeout(60, connect=10)) as client:
      resp = await client.put(
        url, params={'overwrite': 'true'},
        headers={'Authorization': f'Bearer {token}'}, content=data,
      )
      if resp.status_code in (200, 204):
        return path
      logger.warning(f'export volume save failed {resp.status_code}: {resp.text[:200]}')
  except httpx.HTTPError as e:
    logger.warning(f'export volume save error: {e}')
  return None
