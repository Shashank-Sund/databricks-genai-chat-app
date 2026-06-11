"""Persist chat history in a Delta table (no Lakebase dependency).

Why Delta and not a database: it keeps the app portable. To deploy this app
you only need Unity Catalog + a SQL warehouse, which every workspace already
has. No separate Postgres/Lakebase instance to provision.

One row per message. A "conversation" is a group of rows sharing a
conversation_id. Rows are filtered by user_email so each person only ever
sees their own chats.

All reads/writes go through the SQL Statement Execution API (plain HTTP), with
the (host, token) resolved per request, so this respects whatever identity the
caller is running as.
"""

from __future__ import annotations

import logging
import os
import uuid
from datetime import datetime, timezone
from typing import Any

import httpx

logger = logging.getLogger(__name__)


def _table() -> str:
  cat = os.environ.get('CATALOG', 'genai_chat')
  sch = os.environ.get('SCHEMA', 'app')
  tbl = os.environ.get('HISTORY_TABLE', 'chat_history')
  return f'{cat}.{sch}.{tbl}'


def _warehouse_id() -> str:
  wid = os.environ.get('WAREHOUSE_ID')
  if not wid:
    raise RuntimeError('WAREHOUSE_ID is not set.')
  return wid


async def _sql(host: str, token: str, statement: str, params: list[dict] | None = None) -> dict[str, Any]:
  """Run one SQL statement against the configured warehouse. Returns the body."""
  url = f'{host.rstrip("/")}/api/2.0/sql/statements'
  payload: dict[str, Any] = {'statement': statement, 'warehouse_id': _warehouse_id(), 'wait_timeout': '30s'}
  if params:
    payload['parameters'] = params
  async with httpx.AsyncClient(timeout=httpx.Timeout(60, connect=10)) as client:
    resp = await client.post(url, headers={'Authorization': f'Bearer {token}'}, json=payload)
    if resp.status_code != 200:
      raise RuntimeError(f'history SQL failed {resp.status_code}: {resp.text[:300]}')
    body = resp.json()
    state = (body.get('status') or {}).get('state')
    if state != 'SUCCEEDED':
      raise RuntimeError(f'history SQL state {state}: {(body.get("status") or {}).get("error")}')
    return body


def _rows(body: dict[str, Any]) -> list[list]:
  return body.get('result', {}).get('data_array') or []


async def save_message(
  *, host: str, token: str, user_email: str, conversation_id: str,
  role: str, content: str, model: str = '', persona: str = '', title: str = '',
) -> None:
  """Append one message row. Best-effort: a logging failure never breaks chat."""
  try:
    await _sql(
      host, token,
      f'INSERT INTO {_table()} (id, user_email, conversation_id, title, role, content, model, persona, created_at) '
      'VALUES (:id, :ue, :cid, :title, :role, :content, :model, :persona, CAST(:ts AS TIMESTAMP))',
      [
        {'name': 'id', 'value': str(uuid.uuid4())},
        {'name': 'ue', 'value': user_email},
        {'name': 'cid', 'value': conversation_id},
        {'name': 'title', 'value': title[:200]},
        {'name': 'role', 'value': role},
        {'name': 'content', 'value': content},
        {'name': 'model', 'value': model},
        {'name': 'persona', 'value': persona},
        {'name': 'ts', 'value': datetime.now(timezone.utc).isoformat()},
      ],
    )
  except Exception as e:
    logger.warning(f'save_message failed (non-fatal): {e}')


async def list_conversations(*, host: str, token: str, user_email: str, limit: int = 50) -> list[dict]:
  """Return the user's conversations (id + title + last activity), newest first."""
  body = await _sql(
    host, token,
    f'SELECT conversation_id, MAX(title) AS title, MAX(created_at) AS last_at '
    f'FROM {_table()} WHERE user_email = :ue AND title <> "" '
    f'GROUP BY conversation_id ORDER BY last_at DESC LIMIT {int(limit)}',
    [{'name': 'ue', 'value': user_email}],
  )
  return [{'conversation_id': r[0], 'title': r[1], 'last_at': r[2]} for r in _rows(body)]


async def get_conversation(*, host: str, token: str, user_email: str, conversation_id: str) -> list[dict]:
  """Return all messages in one conversation (only if owned by this user)."""
  body = await _sql(
    host, token,
    f'SELECT role, content, model, persona, created_at FROM {_table()} '
    'WHERE user_email = :ue AND conversation_id = :cid ORDER BY created_at ASC',
    [{'name': 'ue', 'value': user_email}, {'name': 'cid', 'value': conversation_id}],
  )
  return [{'role': r[0], 'content': r[1], 'model': r[2], 'persona': r[3], 'created_at': r[4]} for r in _rows(body)]
