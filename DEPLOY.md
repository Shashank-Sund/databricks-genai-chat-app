# Deploying GenAI Chat — Step by Step (read top to bottom)

This gets you from zero to a running, governed chat app in your own Databricks
workspace. It assumes you've never deployed a Databricks App before. The setup
is automated by one script; you mostly just edit a config file and run a few
commands.

---

## What you need first (prerequisites)

- A **Databricks workspace** with **Unity Catalog** and **Databricks Apps** enabled.
- An account that can **create a catalog** (to run the setup script once). Usually a workspace admin or metastore admin.
- The **Databricks CLI** installed and logged in:
  ```
  databricks auth login --host https://YOUR-WORKSPACE.cloud.databricks.com -p myprofile
  ```
- A **serverless SQL warehouse**. Note its **warehouse id** (Compute → SQL Warehouses → your warehouse → the id in the URL).
- The **foundation-model endpoints** you want to offer (Claude, GPT, Gemini, Llama). The built-in Databricks ones are usually already available, you'll list them in step 2.
- **Node.js + npm** (only if you change the UI/branding and want to rebuild the frontend). A prebuilt frontend is already included, so you can skip building if you don't change anything.

---

## Step 1 — Get the code
```
git clone <this-repo-url> genai-chat
cd genai-chat
```

## Step 2 — Edit `config/app.json` (the only file most people touch)
- **branding.name / logo** — your app's name (e.g. `"Acme GPT"`) and logo path.
- **models** — for each model, set `endpoint` to a **model serving endpoint that exists in YOUR workspace**. Check yours with:
  ```
  databricks serving-endpoints list -p myprofile
  ```
  Keep, add, or remove models freely, the dropdown reads this list.
- **personas** — optional. Each is a saved "system prompt" (a behavior preset). Add your own by copying an entry.
- **uc** — the catalog/schema/volume/table names to create. Defaults are fine; change the catalog name if you like.

## Step 3 — Edit `app.yaml`
Set these to match your workspace and `config/app.json`:
- `DATABRICKS_HOST` — your workspace URL.
- `WAREHOUSE_ID` — your serverless SQL warehouse id.
- `CATALOG`, `SCHEMA`, `UPLOADS_VOLUME`, `EXPORTS_VOLUME`, `HISTORY_TABLE` — must match the `uc` block in `config/app.json`.

## Step 4 — (Only if you changed the UI) Build the frontend
```
cd client
npm install
npm run build      # creates client/out
cd ..
```
If you didn't change anything in `client/`, skip this, the prebuilt `client/out` is already in the repo.

## Step 5 — Create the app
```
databricks apps create genai-chat -p myprofile
```
(Use any name; just reuse the same name in the next steps.)

## Step 6 — Run the setup script (this automates everything)
```
python scripts/setup.py --app-name genai-chat --warehouse-id YOUR_WAREHOUSE_ID -p myprofile
```
This **creates** the catalog, schema, the `uploads` + `exports` volumes, and the
`chat_history` table, and **grants the app's service principal** all the access
it needs (catalog/schema/volumes/table + warehouse). Safe to re-run.

## Step 7 — Upload the code and deploy
```
databricks sync . /Workspace/Users/YOUR_EMAIL/genai-chat -p myprofile
databricks apps deploy genai-chat --source-code-path /Workspace/Users/YOUR_EMAIL/genai-chat -p myprofile
```

## Step 8 — Open it
```
databricks apps get genai-chat -p myprofile     # prints the app URL
```
Open the URL. You're signed in automatically (SSO). Try a chat, switch models,
upload a PDF, export to Word/PDF.

---

## Recommended: turn on AI Gateway (governance)
The app works **without** AI Gateway. Turning it on adds **logging of every
prompt/response, per-user rate limits and cost caps, and PII guardrails**, all
at the model-endpoint level, with no app change.

Follow the click-by-click guide: **[Databricks AI Gateway Setup Guide](https://github.com/Shashank-Sund/databricks-ai-gateway-setup-guide)**.
Enable it on each model endpoint your app uses.

## Access control (who can use what)
- **Who can open the app:** in the workspace, go to your app → **Permissions** and grant **Can Use** to the **Unity Catalog groups** (your existing users/groups) who should have access.
- **Who can use which model:** set **CAN QUERY** on each model serving endpoint for the right groups. A user who isn't allowed a model will be blocked automatically (the call returns an error), even if the model appears in the dropdown.
- **Chat history is private per user** automatically, each person only ever sees their own conversations (keyed on their signed-in identity).

---

## Customizing the app (no coding needed)

Everything here is edited in **`config/app.json`**, then you redeploy (see "After any change" below).

### Add or change a model
Find the `models` list. Each entry looks like:
```json
{ "id": "claude-opus", "label": "Claude Opus 4.8", "endpoint": "databricks-claude-opus-4-8" }
```
- `id` , short internal name, no spaces (the app uses this internally).
- `label` , what users see in the dropdown. **Put the version here** so it's unambiguous.
- `endpoint` , the **exact serving-endpoint name in your workspace**. List yours with:
  ```
  databricks serving-endpoints list -p myprofile
  ```
- **Add a model:** copy a line, change the three fields.
- **Remove a model:** delete its line.
- **Upgrade a version:** change `endpoint` (and `label`).
A model only works if its `endpoint` actually exists in your workspace.

**Restrict a model to certain groups (optional).** Add an `allowed_groups` list to a model:
```json
{ "id": "claude-opus", "label": "Claude Opus 4.8", "endpoint": "databricks-claude-opus-4-8",
  "allowed_groups": ["bi-team", "exec"] }
```
Then only users in `bi-team` or `exec` (your existing workspace groups) see and can use that model; everyone else won't see it in the dropdown and is blocked from calling it. Models with no `allowed_groups` are available to everyone (the default).

This is **off by default and safe**: if you set no `allowed_groups`, nothing changes and there's zero overhead. For the restriction to actually take effect, the app must be able to read each user's groups, which requires **user authorization enabled** on the app (add the `serving.serving-endpoints` user-auth scope when you deploy). If groups can't be read, the app **fails open** (shows the model) so no one is ever locked out by accident.

### Add a persona
A persona is a saved instruction that sets how the assistant behaves. Find the `personas` list and add:
```json
{ "id": "grant_writer", "label": "Grant writer",
  "system": "You are an expert grant writer. Use a formal tone with clear aims and significance." }
```
- `id` = short name, `label` = dropdown text, `system` = the instruction the model follows.
- Delete an entry to remove a persona. (Personas don't change which model runs, only its behavior.)

### Change the name / logo (branding)
Edit the `branding` block (`name`, `tagline`, `logo`). Drop a logo file into `client/public/logos/` and point `logo` at it (e.g. `/logos/acme.svg`).

### After any change
Redeploy so it takes effect:
```
# only if you changed branding/logo or any UI:
cd client && npm run build && cd ..

databricks sync . /Workspace/Users/YOUR_EMAIL/genai-chat -p myprofile
databricks apps deploy genai-chat --source-code-path /Workspace/Users/YOUR_EMAIL/genai-chat -p myprofile
```
Models and personas are read from config at startup, so a redeploy/restart picks them up. (If you added a brand-new catalog/volume name in the `uc` block, re-run `python scripts/setup.py ...` so it gets created and granted.)

---

## Troubleshooting
- **Site shows `{"detail":"Not Found"}`** → the frontend wasn't built/synced. Run Step 4, then re-sync (Step 7) and redeploy.
- **A model errors with 403 / not authorized** → the app's service principal (or the user) doesn't have `CAN QUERY` on that endpoint. Grant it.
- **A model errors with "not found"** → the `endpoint` name in `config/app.json` doesn't match a real endpoint in your workspace. Fix it (Step 2).
- **Check app status / logs** → `databricks apps get genai-chat`, and open `{app-url}/logz` in a browser.
- **SQL/permission errors during setup** → make sure the account running `setup.py` can create a catalog, and that `--warehouse-id` is a warehouse you can use.
