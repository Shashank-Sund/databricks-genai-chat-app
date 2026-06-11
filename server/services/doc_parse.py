"""Parse a document PDF stored in a UC Volume via ai_parse_document.

ai_parse_document runs on a serverless SQL warehouse and returns a JSON
document with an `elements` list. Each element carries a `bbox[].page_id`,
so to reconstruct pages we bucket the elements by `page_id` and concatenate
their content. A fallback path handles older response shapes that surface a
flat `pages` list directly.

The Statement Execution API call uses `wait_timeout=50s` with
`on_wait_timeout=CONTINUE`. If the statement isn't terminal at the 50s mark
(common when the warehouse is cold), the function falls back to polling the
statement ID until it reaches a terminal state, bounded by a 120s deadline.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Any

import httpx

logger = logging.getLogger(__name__)

_TERMINAL_STATES = {'SUCCEEDED', 'FAILED', 'CANCELED', 'CLOSED'}
_POLL_INTERVAL_S = 2.0
# 120s is well above the typical cold-warehouse start (15-30s) + parse time
# (a few seconds for a 30-page PDF). If this trips, something else is wrong.
_POLL_TIMEOUT_S = 120.0


def _format_status_error(status: dict[str, Any]) -> str:
  """Render the Statement Execution API status block as a single error string."""
  state = status.get('state', 'UNKNOWN')
  err = status.get('error') or {}
  message = err.get('message') or 'no error message provided'
  error_code = err.get('error_code')
  if error_code:
    return f'ai_parse_document SQL state {state} ({error_code}): {message}'
  return f'ai_parse_document SQL state {state}: {message}'


async def parse_pdf_in_volume(*, host: str, token: str, volume_path: str) -> dict[str, Any]:
  """Run ai_parse_document on a PDF in a UC Volume.

  Returns:
    {
      "pages": [{"page": 1, "text": "...", "char_count": int}, ...],
      "page_count": int,
      "total_chars": int,
    }
  """
  warehouse_id = os.environ.get('WAREHOUSE_ID')
  if not warehouse_id:
    raise RuntimeError('WAREHOUSE_ID env var not set')

  sql = f"""
  SELECT ai_parse_document(content) AS parsed
  FROM read_files('{volume_path}', format => 'binaryFile')
  """
  base = host.rstrip('/')
  url = f'{base}/api/2.0/sql/statements'
  payload = {
    'statement': sql,
    'warehouse_id': warehouse_id,
    'wait_timeout': '50s',
    'on_wait_timeout': 'CONTINUE',
  }
  headers = {'Authorization': f'Bearer {token}'}
  async with httpx.AsyncClient(timeout=httpx.Timeout(90, connect=10)) as client:
    resp = await client.post(url, headers=headers, json=payload)
    if resp.status_code != 200:
      raise RuntimeError(f'ai_parse_document call failed {resp.status_code}: {resp.text[:500]}')
    body = resp.json()
    status = body.get('status') or {}
    state = status.get('state')
    statement_id = body.get('statement_id')

    deadline = asyncio.get_event_loop().time() + _POLL_TIMEOUT_S
    while state not in _TERMINAL_STATES:
      if not statement_id:
        raise RuntimeError(f'ai_parse_document SQL state {state}: missing statement_id, cannot poll')
      if asyncio.get_event_loop().time() > deadline:
        raise RuntimeError(
          f'ai_parse_document polling timed out after {_POLL_TIMEOUT_S:.0f}s in state {state}'
        )
      await asyncio.sleep(_POLL_INTERVAL_S)
      poll = await client.get(f'{base}/api/2.0/sql/statements/{statement_id}', headers=headers)
      if poll.status_code != 200:
        raise RuntimeError(f'ai_parse_document poll failed {poll.status_code}: {poll.text[:500]}')
      body = poll.json()
      status = body.get('status') or {}
      state = status.get('state')

    if state != 'SUCCEEDED':
      raise RuntimeError(_format_status_error(status))

    rows = body.get('result', {}).get('data_array') or []
    if not rows or not rows[0]:
      raise RuntimeError('ai_parse_document returned no rows')

    parsed_raw = rows[0][0]

  if isinstance(parsed_raw, str):
    try:
      parsed_raw = json.loads(parsed_raw)
    except json.JSONDecodeError:
      logger.warning('ai_parse_document returned non-JSON string; treating as plain text')
      return {
        'pages': [{'page': 1, 'text': parsed_raw, 'char_count': len(parsed_raw)}],
        'page_count': 1,
        'total_chars': len(parsed_raw),
      }

  pages_list: list[dict[str, Any]] = []
  if isinstance(parsed_raw, dict):
    document = parsed_raw.get('document') or {}
    elements = document.get('elements') or []

    if elements:
      # ai_parse_document returns elements with bbox[].page_id that group into pages
      from collections import defaultdict

      page_buckets: dict[int, list[str]] = defaultdict(list)
      for el in elements:
        if not isinstance(el, dict):
          continue
        content = el.get('content', '')
        if not content:
          continue
        bboxes = el.get('bbox') or []
        page_id = 0
        if bboxes and isinstance(bboxes[0], dict):
          page_id = int(bboxes[0].get('page_id', 0))
        page_buckets[page_id].append(str(content))

      for page_id in sorted(page_buckets):
        text = '\n\n'.join(page_buckets[page_id])
        pages_list.append(
          {'page': page_id + 1, 'text': text, 'char_count': len(text)}
        )
    else:
      # Fallback: some versions return a flat pages list
      raw_pages = parsed_raw.get('pages') or document.get('pages') or []
      for i, p in enumerate(raw_pages, 1):
        if isinstance(p, dict):
          text = p.get('text') or p.get('content') or ''
          page_num = p.get('page_number') or p.get('page') or i
        else:
          text = str(p)
          page_num = i
        pages_list.append(
          {'page': int(page_num), 'text': text, 'char_count': len(text)}
        )

  if not pages_list:
    raise RuntimeError('Could not extract any pages from ai_parse_document output')

  total_chars = sum(p['char_count'] for p in pages_list)
  logger.info(
    'ai_parse_document: %d pages, %d total chars', len(pages_list), total_chars
  )

  return {
    'pages': pages_list,
    'page_count': len(pages_list),
    'total_chars': total_chars,
  }


def flatten_for_prompt(parsed: dict[str, Any], max_chars: int | None = None) -> str:
  """Flatten parsed pages into a single string with page markers for the LLM.

  When max_chars is None, no truncation is applied. Sonnet 4.6 has a 200k token
  input window, so the full text of a typical document fits comfortably.
  """
  out: list[str] = []
  total = 0
  for p in parsed.get('pages', []):
    page_num = p.get('page', 0)
    text = (p.get('text') or '').strip()
    if not text:
      continue
    chunk = f'\n===== PAGE {page_num} =====\n{text}'
    if max_chars is not None and total + len(chunk) > max_chars:
      remaining = max_chars - total
      out.append(chunk[:remaining])
      out.append('\n[TRUNCATED]')
      break
    out.append(chunk)
    total += len(chunk)
  return ''.join(out)
