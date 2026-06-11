"""POST /api/chat - stream a model reply, plus history endpoints.

The client sends the visible conversation, the new message, which model to use,
and which persona. We resolve the model's serving endpoint and the persona's
system prompt from config/app.json, stream the reply token by token, and
persist both the user message and the assistant reply to the Delta history
table so the conversation survives a refresh.

Nothing here depends on AI Gateway. We just call the serving endpoint; if AI
Gateway is enabled on that endpoint, the call is governed automatically.
"""

from __future__ import annotations

import json
import logging
import uuid
from typing import AsyncIterator

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from ..config_loader import config_loader
from ..services import history_store, model_access
from ..services.credentials import get_creds
from ..services.model_client import _endpoint_for, list_models, stream_chat
from ..services.rbac_simple import get_principal

logger = logging.getLogger(__name__)
router = APIRouter()

MAX_HISTORY_TURNS = 12


class ChatTurn(BaseModel):
  role: str
  content: str


class ChatRequest(BaseModel):
  message: str = Field(min_length=1)
  conversation_id: str | None = None
  model_id: str = 'claude-sonnet'
  persona_id: str = 'general'
  history: list[ChatTurn] = Field(default_factory=list)


def _sse(obj: dict) -> bytes:
  return f'data: {json.dumps(obj)}\n\n'.encode('utf-8')


def _persona_system(persona_id: str) -> str:
  for p in config_loader.app_config.get('personas', []):
    if p.get('id') == persona_id:
      return p.get('system', '')
  return 'You are a helpful, accurate assistant. Be clear and concise.'


@router.post('/chat')
async def chat(request: Request, body: ChatRequest):
  """Stream a reply from the chosen model + persona, and save the exchange."""
  principal = get_principal(request)
  creds = get_creds(request)

  models = list_models(config_loader.app_config)
  selected = next((m for m in models if m.get('id') == body.model_id), None)

  # Enforce optional per-model group restriction (no-op unless allowed_groups is
  # set on this model; fails open if the user's groups can't be determined).
  if selected and selected.get('allowed_groups'):
    groups = model_access.get_user_groups(request)
    if not model_access.allowed(selected, groups):
      raise HTTPException(403, 'You do not have access to this model.')

  endpoint = _endpoint_for(body.model_id, models)
  system = _persona_system(body.persona_id)

  # Tell the model which model + persona is active so it can report correctly
  # and so a mid-chat switch is observable (otherwise it just echoes the earlier
  # conversation, and LLMs don't reliably know their own model name).
  model_label = next((m['label'] for m in models if m.get('id') == body.model_id), body.model_id)
  personas = config_loader.app_config.get('personas', [])
  persona_label = next((p['label'] for p in personas if p.get('id') == body.persona_id), body.persona_id)
  system = (
    f"{system}\n\n[Active setup: you are responding via the '{model_label}' model "
    f"using the '{persona_label}' persona. The user may switch these between messages; "
    f"always go by THIS line, not earlier messages. If asked which model or persona is "
    f"active, answer with exactly these names.]"
  )

  conversation_id = body.conversation_id or str(uuid.uuid4())
  is_new = body.conversation_id is None
  title = body.message.strip()[:60] if is_new else ''

  messages = [
    {'role': t.role, 'content': t.content}
    for t in body.history[-MAX_HISTORY_TURNS:]
    if t.role in ('user', 'assistant')
  ]
  messages.append({'role': 'user', 'content': body.message})

  async def stream() -> AsyncIterator[bytes]:
    yield _sse({'type': 'meta', 'conversation_id': conversation_id})
    buf: list[str] = []
    try:
      async for delta in stream_chat(
        host=creds.host, token=creds.token, endpoint=endpoint,
        system=system, messages=messages,
      ):
        buf.append(delta)
        yield _sse({'type': 'token', 'delta': delta})
    except Exception as e:
      logger.exception('chat stream failed')
      yield _sse({'type': 'error', 'message': str(e)})
      return

    reply = ''.join(buf)
    # Persist the exchange (best-effort; never blocks the user).
    await history_store.save_message(
      host=creds.host, token=creds.token, user_email=principal.email,
      conversation_id=conversation_id, role='user', content=body.message,
      model=body.model_id, persona=body.persona_id, title=title,
    )
    await history_store.save_message(
      host=creds.host, token=creds.token, user_email=principal.email,
      conversation_id=conversation_id, role='assistant', content=reply,
      model=body.model_id, persona=body.persona_id,
    )
    yield _sse({'type': 'done', 'conversation_id': conversation_id})

  return StreamingResponse(
    stream(),
    media_type='text/event-stream',
    headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'},
  )


@router.get('/conversations')
async def conversations(request: Request):
  """List the current user's saved conversations (newest first)."""
  principal = get_principal(request)
  creds = get_creds(request)
  try:
    items = await history_store.list_conversations(
      host=creds.host, token=creds.token, user_email=principal.email
    )
  except Exception as e:
    logger.warning(f'list_conversations failed: {e}')
    items = []
  return {'conversations': items}


@router.get('/conversations/{conversation_id}')
async def conversation_detail(request: Request, conversation_id: str):
  """Return all messages in one of the current user's conversations."""
  principal = get_principal(request)
  creds = get_creds(request)
  msgs = await history_store.get_conversation(
    host=creds.host, token=creds.token,
    user_email=principal.email, conversation_id=conversation_id,
  )
  return {'conversation_id': conversation_id, 'messages': msgs}
