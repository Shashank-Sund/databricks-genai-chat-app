# GenAI Chat

An open-source, governed multi-model chat app you deploy as a Databricks App in
your own workspace. Users pick a model (Claude, GPT, Gemini, Llama, whatever you
expose), chat with personas you define, upload and analyze documents, and export
any reply to **Word, PDF, or Markdown**. Every model call runs on your own
foundation-model endpoints, so the data never leaves your tenant, and it works
**with or without AI Gateway** (turning Gateway on adds logging, rate limits,
and guardrails with no app change).

Think "the AI Playground, but branded, deployable, with file analysis, document
export, saved per-user history, and per-model access control."

## What's in the box

- **React + FastAPI app** deployed as a Databricks App, with SSO login by default.
- **Multi-model picker** , every model maps to a serving endpoint you list in `config/app.json`. Switching models mid-conversation routes to a different endpoint, verifiably.
- **Personas** , reusable system-prompt presets (general assistant, document writer, plain-language editor, analyst) that you can rename, edit, or extend in config.
- **File upload + analyze** , drop a PDF (up to 100 pages), the app parses it with `ai_parse_document` and feeds it to the model.
- **Document export** , send any assistant reply to Word (`.docx`), PDF, or Markdown, downloaded straight from the chat.
- **Per-user chat history** in a Delta table, each person only ever sees their own conversations (keyed on their signed-in identity).
- **Optional per-model access control** , restrict a model to specific workspace groups with one line of config. Off by default, fails open, zero overhead when unused.
- **Automated setup** , one script creates the catalog/schema/volumes/table and grants the app's service principal everything it needs.

## Quick deploy

You deploy this **entirely inside Databricks, in your browser, no command line**.
Full plain-language, step-by-step guide is in **[`DEPLOY.md`](DEPLOY.md)** (written
to assume you've never deployed a Databricks App before). Short version:

1. **Workspace -> Create -> Git folder** , paste this repo's URL to pull the code into your workspace.
2. **Edit `config/app.json`** (branding, models, personas) and **`app.yaml`** (workspace URL, warehouse id) right in the workspace editor.
3. **Compute -> Apps -> Create app -> Create a custom app** , point it at that folder and Deploy. This auto-creates the app's service principal.
4. Open **`scripts/setup_notebook`** in the Git folder, set the `app_name` widget, and **Run all** , it creates the Unity Catalog objects and grants the app's service principal.
5. **Redeploy** the app and open its URL.

A prebuilt frontend is committed under `client/out`, so there's nothing to build.
Prefer automation? There's an optional CLI path at the end of [`DEPLOY.md`](DEPLOY.md).

## Customizing (no coding needed)

Everything below is edited in **`config/app.json`**, then redeploy. Full details
with examples are in [`DEPLOY.md`](DEPLOY.md#customizing-the-app-no-coding-needed).

- **Add or change a model** , add an entry with `id`, `label`, and the serving `endpoint` name in your workspace.
- **Add a persona** , add an entry with `id`, `label`, and a `system` prompt.
- **Restrict a model to groups** , add `"allowed_groups": ["bi-team", "exec"]` to a model. Only those workspace groups see and can use it; everyone else won't see it in the dropdown.
- **Branding** , edit the `branding` block (name, tagline, logo).

## Recommended: turn on AI Gateway

The app works without it. Enabling AI Gateway on your model endpoints adds
prompt/response logging, per-user rate limits, cost caps, and PII guardrails,
all at the endpoint level with no app change. See the prereqs section of
[`DEPLOY.md`](DEPLOY.md#recommended-turn-on-ai-gateway).

## Architecture

```
Browser (SSO) -> Databricks App (React + FastAPI)
                  -> Foundation Model serving endpoints (Claude / GPT / Gemini / Llama)
                  -> Serverless SQL warehouse (ai_parse_document, history reads/writes)
                  -> Unity Catalog (uploads + exports volumes, chat_history Delta table)
```

The app authenticates to your data with its own **service principal** (auto-created
when you create the app and granted by `scripts/setup.py`). User identity comes from
the Apps SSO headers; per-user history isolation and optional per-model access
control are enforced at the app layer.

## License

Apache 2.0. See [`LICENSE`](LICENSE).
