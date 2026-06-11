import { useEffect, useRef, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { toast } from 'sonner';
import {
  Send,
  Paperclip,
  Plus,
  Loader2,
  FileDown,
  MessageSquare,
} from 'lucide-react';

interface Labeled {
  id: string;
  label: string;
}
interface AppCfg {
  branding: { name: string; tagline?: string; logo?: string };
  models: Labeled[];
  personas: Labeled[];
  upload: { max_pages: number; max_mb: number };
}
interface Msg {
  role: 'user' | 'assistant';
  content: string;
  model?: string;
}
interface ConvSummary {
  conversation_id: string;
  title: string;
}

const FALLBACK_CFG: AppCfg = {
  branding: { name: 'GenAI Chat', tagline: '' },
  models: [{ id: 'claude-sonnet', label: 'Claude Sonnet' }],
  personas: [{ id: 'general', label: 'General assistant' }],
  upload: { max_pages: 100, max_mb: 50 },
};

export function ChatPage() {
  const [cfg, setCfg] = useState<AppCfg>(FALLBACK_CFG);
  const [email, setEmail] = useState<string>('');
  const [model, setModel] = useState<string>('claude-sonnet');
  const [persona, setPersona] = useState<string>('general');
  const [messages, setMessages] = useState<Msg[]>([]);
  const [input, setInput] = useState<string>('');
  const [streaming, setStreaming] = useState<boolean>(false);
  const [uploading, setUploading] = useState<boolean>(false);
  const [convs, setConvs] = useState<ConvSummary[]>([]);
  const [convId, setConvId] = useState<string | null>(null);
  const [loadingConv, setLoadingConv] = useState<string | null>(null);
  const convCache = useRef<Record<string, Msg[]>>({});
  const endRef = useRef<HTMLDivElement | null>(null);
  const fileRef = useRef<HTMLInputElement | null>(null);
  const taRef = useRef<HTMLTextAreaElement | null>(null);

  function autoGrow() {
    const el = taRef.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = Math.min(el.scrollHeight, 220) + 'px';
  }

  useEffect(() => {
    fetch('/api/config/app')
      .then((r) => r.json())
      .then((c: AppCfg) => {
        setCfg(c);
        if (c.models?.length) setModel(c.models[0].id);
        if (c.personas?.length) setPersona(c.personas[0].id);
      })
      .catch(() => {});
    fetch('/api/me')
      .then((r) => r.json())
      .then((m) => setEmail(m.email || ''))
      .catch(() => {});
    refreshConversations();
  }, []);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages]);

  function refreshConversations() {
    fetch('/api/conversations')
      .then((r) => r.json())
      .then((d) => setConvs(d.conversations || []))
      .catch(() => {});
  }

  async function loadConversation(id: string) {
    setConvId(id); // immediate highlight so the click feels responsive
    if (convCache.current[id]) {
      setMessages(convCache.current[id]); // instant on repeat clicks
      return;
    }
    setLoadingConv(id);
    try {
      const r = await fetch(`/api/conversations/${id}`);
      const d = await r.json();
      const msgs = (d.messages || []).map((m: Msg) => ({ role: m.role, content: m.content }));
      convCache.current[id] = msgs;
      setMessages(msgs);
    } catch {
      toast.error('Could not load that conversation.');
    } finally {
      setLoadingConv(null);
    }
  }

  function newChat() {
    setMessages([]);
    setConvId(null);
  }

  async function send() {
    const text = input.trim();
    if (!text || streaming) return;
    setInput('');
    if (taRef.current) taRef.current.style.height = 'auto';
    const history = messages.map((m) => ({ role: m.role, content: m.content }));
    const next = [...messages, { role: 'user' as const, content: text }];
    setMessages([...next, { role: 'assistant', content: '', model }]);
    setStreaming(true);

    try {
      const resp = await fetch('/api/chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          message: text,
          conversation_id: convId,
          model_id: model,
          persona_id: persona,
          history,
        }),
      });
      if (!resp.ok || !resp.body) throw new Error('Chat request failed');
      const reader = resp.body.getReader();
      const decoder = new TextDecoder();
      let buf = '';
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buf += decoder.decode(value, { stream: true });
        const parts = buf.split('\n\n');
        buf = parts.pop() || '';
        for (const part of parts) {
          const line = part.trim();
          if (!line.startsWith('data:')) continue;
          const payload = line.slice(5).trim();
          if (!payload) continue;
          let evt: any;
          try {
            evt = JSON.parse(payload);
          } catch {
            continue;
          }
          if (evt.type === 'meta' && evt.conversation_id) {
            setConvId(evt.conversation_id);
          } else if (evt.type === 'token') {
            setMessages((cur) => {
              const copy = [...cur];
              copy[copy.length - 1] = {
                ...copy[copy.length - 1],
                content: copy[copy.length - 1].content + evt.delta,
              };
              return copy;
            });
          } else if (evt.type === 'error') {
            toast.error(evt.message || 'Model error');
          } else if (evt.type === 'done') {
            refreshConversations();
          }
        }
      }
    } catch (e) {
      toast.error('Something went wrong talking to the model.');
    } finally {
      setStreaming(false);
    }
  }

  async function onFile(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    e.target.value = '';
    if (!file.name.toLowerCase().endsWith('.pdf')) {
      toast.error('Please upload a PDF.');
      return;
    }
    setUploading(true);
    setMessages((cur) => [
      ...cur,
      { role: 'user', content: `📄 Uploaded **${file.name}** for analysis.` },
      { role: 'assistant', content: '_Analyzing document..._', model },
    ]);
    try {
      const fd = new FormData();
      fd.append('file', file);
      fd.append('model_id', model);
      const r = await fetch('/api/upload', { method: 'POST', body: fd });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || 'Upload failed');
      setMessages((cur) => {
        const copy = [...cur];
        copy[copy.length - 1] = {
          role: 'assistant',
          content: `**Analysis of ${d.filename}** (${d.page_count} pages)\n\n${d.analysis}`,
          model,
        };
        return copy;
      });
    } catch (err: any) {
      setMessages((cur) => {
        const copy = [...cur];
        copy[copy.length - 1] = { role: 'assistant', content: `Sorry, the analysis failed: ${err.message}` };
        return copy;
      });
      toast.error('Document analysis failed.');
    } finally {
      setUploading(false);
    }
  }

  async function exportMsg(content: string, fmt: 'docx' | 'pdf' | 'md') {
    try {
      const r = await fetch('/api/export', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ content, format: fmt, title: cfg.branding.name }),
      });
      if (!r.ok) throw new Error('Export failed');
      const blob = await r.blob();
      const dispo = r.headers.get('Content-Disposition') || '';
      const m = dispo.match(/filename="([^"]+)"/);
      const name = m ? m[1] : `export.${fmt}`;
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = name;
      a.click();
      URL.revokeObjectURL(url);
    } catch {
      toast.error('Export failed.');
    }
  }

  return (
    <div className="flex h-screen bg-neutral-50 text-neutral-900">
      {/* Sidebar */}
      <aside className="flex w-64 flex-col border-r border-neutral-200 bg-white">
        <div className="px-4 py-4 border-b border-neutral-200">
          <div className="text-lg font-semibold">{cfg.branding.name}</div>
          {cfg.branding.tagline && (
            <div className="text-xs text-neutral-500">{cfg.branding.tagline}</div>
          )}
        </div>
        <button
          onClick={newChat}
          className="mx-3 mt-3 flex items-center gap-2 rounded-md border border-neutral-300 px-3 py-2 text-sm hover:bg-neutral-100"
        >
          <Plus size={16} /> New chat
        </button>
        <div className="mt-3 flex-1 overflow-y-auto px-2">
          {convs.map((c) => (
            <button
              key={c.conversation_id}
              onClick={() => loadConversation(c.conversation_id)}
              className={`mb-1 flex w-full items-center gap-2 truncate rounded-md px-2 py-2 text-left text-sm hover:bg-neutral-100 ${
                convId === c.conversation_id ? 'bg-neutral-100' : ''
              }`}
            >
              {loadingConv === c.conversation_id ? (
                <Loader2 size={14} className="shrink-0 animate-spin text-neutral-400" />
              ) : (
                <MessageSquare size={14} className="shrink-0 text-neutral-400" />
              )}
              <span className="truncate">{c.title || 'Untitled'}</span>
            </button>
          ))}
        </div>
        {email && (
          <div className="border-t border-neutral-200 px-4 py-3 text-xs text-neutral-500 truncate">
            {email}
          </div>
        )}
      </aside>

      {/* Main */}
      <main className="flex flex-1 flex-col">
        {/* Header: model + persona */}
        <header className="flex items-center gap-3 border-b border-neutral-200 bg-white px-6 py-3">
          <label className="text-xs text-neutral-500">Model</label>
          <select
            value={model}
            onChange={(e) => setModel(e.target.value)}
            className="rounded-md border border-neutral-300 bg-white px-2 py-1 text-sm text-neutral-900"
          >
            {cfg.models.map((m) => (
              <option key={m.id} value={m.id}>
                {m.label}
              </option>
            ))}
          </select>
          <label className="ml-4 text-xs text-neutral-500">Persona</label>
          <select
            value={persona}
            onChange={(e) => setPersona(e.target.value)}
            className="rounded-md border border-neutral-300 bg-white px-2 py-1 text-sm text-neutral-900"
          >
            {cfg.personas.map((p) => (
              <option key={p.id} value={p.id}>
                {p.label}
              </option>
            ))}
          </select>
        </header>

        {/* Messages */}
        <div className="flex-1 overflow-y-auto px-6 py-6">
          {messages.length === 0 && (
            <div className="mx-auto mt-20 max-w-xl text-center text-neutral-400">
              <div className="text-xl font-medium text-neutral-600">
                {cfg.branding.name}
              </div>
              <p className="mt-2 text-sm">
                Pick a model and persona, then create a document, ask a question, or
                upload a PDF to analyze. Export any answer to Word or PDF.
              </p>
            </div>
          )}
          <div className="mx-auto max-w-3xl space-y-6">
            {messages.map((m, i) =>
              m.role === 'user' ? (
                <div key={i} className="flex justify-end">
                  <div
                    className="max-w-[80%] whitespace-pre-wrap rounded-2xl px-4 py-2 text-white"
                    style={{ backgroundColor: '#0A84FF' }}
                  >
                    {m.content}
                  </div>
                </div>
              ) : (
                <div key={i} className="flex justify-start">
                  <div className="max-w-[85%] rounded-2xl bg-neutral-100 px-4 py-3 text-neutral-900">
                    <div className="prose prose-sm max-w-none prose-neutral">
                      <ReactMarkdown remarkPlugins={[remarkGfm]}>{m.content || ' '}</ReactMarkdown>
                    </div>
                    {m.content && !streaming && (
                      <div className="mt-2 flex items-center gap-2 border-t border-neutral-200 pt-2 text-xs text-neutral-500">
                        <FileDown size={14} />
                        <span>Export:</span>
                        <button className="hover:text-neutral-900" onClick={() => exportMsg(m.content, 'docx')}>Word</button>
                        <button className="hover:text-neutral-900" onClick={() => exportMsg(m.content, 'pdf')}>PDF</button>
                        <button className="hover:text-neutral-900" onClick={() => exportMsg(m.content, 'md')}>Markdown</button>
                      </div>
                    )}
                  </div>
                </div>
              )
            )}
            <div ref={endRef} />
          </div>
        </div>

        {/* Input */}
        <div className="border-t border-neutral-200 bg-white px-6 py-4">
          <div className="mx-auto flex max-w-3xl items-end gap-2">
            <input ref={fileRef} type="file" accept="application/pdf" hidden onChange={onFile} />
            <button
              onClick={() => fileRef.current?.click()}
              disabled={uploading || streaming}
              title="Upload a PDF to analyze"
              className="rounded-md border border-neutral-300 p-2 hover:bg-neutral-100 disabled:opacity-50"
            >
              {uploading ? <Loader2 size={18} className="animate-spin" /> : <Paperclip size={18} />}
            </button>
            <textarea
              ref={taRef}
              value={input}
              onChange={(e) => {
                setInput(e.target.value);
                autoGrow();
              }}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey) {
                  e.preventDefault();
                  send();
                }
              }}
              rows={1}
              placeholder="Ask anything, or describe the document you want created..."
              style={{ backgroundColor: '#ffffff', color: '#18181b', colorScheme: 'light' }}
              className="flex-1 resize-none overflow-y-auto rounded-md border border-neutral-300 px-3 py-2 text-sm placeholder:text-neutral-400 focus:outline-none focus:ring-2 focus:ring-neutral-400"
            />
            <button
              onClick={send}
              disabled={streaming || !input.trim()}
              className="rounded-md bg-neutral-900 p-2 text-white hover:bg-neutral-700 disabled:opacity-50"
            >
              {streaming ? <Loader2 size={18} className="animate-spin" /> : <Send size={18} />}
            </button>
          </div>
          <div className="mx-auto mt-2 max-w-3xl text-center text-[11px] text-neutral-400">
            Runs in your tenant. Enable AI Gateway on your model endpoints to add logging, cost caps, and guardrails.
          </div>
        </div>
      </main>
    </div>
  );
}
