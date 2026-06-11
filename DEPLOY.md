# Deploying GenAI Chat , step by step

This gets you from zero to a running, governed chat app in your own Databricks
workspace. It assumes you've never deployed a Databricks App before.

**You do everything inside Databricks, in your browser. No local machine, no
command line.** (There's an optional CLI path at the bottom if you prefer
automation, but you don't need it.)

---

## What you need first (prerequisites)

- A **Databricks workspace** with **Unity Catalog** and **Databricks Apps** enabled.
- An account that can **create a catalog** (a workspace or metastore admin) , needed once, to run the setup notebook.
- A **serverless SQL warehouse**. Note its **id** (Compute -> SQL Warehouses -> your warehouse -> the id at the end of the URL).
- The **foundation-model endpoints** you want to offer (Claude, GPT, Gemini, Llama). The built-in Databricks ones are usually already available.

That's it. Everything below happens in the Databricks UI.

---

## Step 1 , pull the code into your workspace (Git folder)

This puts an editable copy of the app in your workspace so you can change the
config in the browser.

1. In the sidebar, click **Workspace**.
2. Click your home folder, then **Create -> Git folder**.
3. Paste the repository URL (the GitHub URL you were given) and click **Create Git folder**.

You now have a folder with all the app files. You can open and edit any of them
right in Databricks.

> Prefer not to use a Git folder? You can instead point the app directly at the
> GitHub repo when you create it (Step 3 has a note on this). The Git-folder
> route is recommended because it lets you edit the config in the workspace.

## Step 2 , edit two files (in the workspace editor)

Open these from the Git folder you just created and edit them in place.

**`config/app.json`** , the only file most people change:
- **branding.name / tagline / logo** , your app's name and look.
- **models** , for each model, set `endpoint` to a **serving endpoint that exists in your workspace**. Keep, add, or remove models freely; the dropdown reads this list. (See "Customizing" below for how to find endpoint names and how to restrict a model to certain groups.)
- **personas** , optional behavior presets. Add your own by copying an entry.
- **uc** , the catalog/schema/volume/table names the setup notebook will create. Defaults are fine.

**`app.yaml`** , set:
- `DATABRICKS_HOST` , your workspace URL (e.g. `https://YOUR-WORKSPACE.cloud.databricks.com`).
- `WAREHOUSE_ID` , your serverless SQL warehouse id from the prerequisites.
- `CATALOG`, `SCHEMA`, `UPLOADS_VOLUME`, `EXPORTS_VOLUME`, `HISTORY_TABLE` , must match the `uc` block in `config/app.json` (the defaults already match).

## Step 3 , create the app

1. Open the **app switcher** (top of the sidebar) and choose **Databricks Apps**, or go to **Compute -> Apps**.
2. Click **Create app -> Create a custom app**.
3. Give it a name (e.g. `genai-chat`) and create it. **This automatically creates the app's service principal** (its own identity, used to read your data).
4. For the source code, point it at the **workspace folder** from Step 1 and **Deploy**.

> Alternative (no Git folder): in the app's setup you can choose **Git** as the
> source, paste the GitHub repo URL, and pick the `main` branch. The app then
> reads the code from GitHub on each deploy. If you do this, you'll edit config
> by forking the repo first, since you can't edit our files directly.

The first deploy will succeed, but the app can't reach your data yet , that's the
next step.

## Step 4 , run the setup notebook (creates data + grants access)

1. In the Git folder, open **`scripts/setup_notebook`**.
2. Attach it to serverless or any cluster.
3. At the top, set the two widgets:
   - **app_name** , the exact name of the app you created in Step 3.
   - **warehouse_id** , your SQL warehouse id (or leave blank to auto-pick).
4. Click **Run all**.

This creates the catalog, schema, the `uploads` + `exports` volumes, and the
`chat_history` table, and **grants the app's service principal** everything it
needs (catalog/schema/volumes/table + warehouse). It's safe to re-run.

## Step 5 , redeploy and open

1. Go back to your app (**Compute -> Apps -> your app**).
2. Click **Deploy** again (or restart) so it picks up the new access.
3. Open the app URL shown on the app page.

You're signed in automatically (SSO). Try a chat, switch models, upload a PDF,
export to Word/PDF.

---

## Recommended: turn on AI Gateway (governance)

The app works **without** AI Gateway. Turning it on adds **logging of every
prompt/response, per-user rate limits and cost caps, and PII guardrails**, all
at the model-endpoint level, with no app change.

Follow the click-by-click guide: **[Databricks AI Gateway Setup Guide](https://github.com/Shashank-Sund/databricks-ai-gateway-setup-guide)**.
Enable it on each model endpoint your app uses.

## Identity, access, and onboarding (read this)

### How the app knows who the user is
Automatically, via Databricks SSO. When someone opens the app URL they're already
signed in to Databricks, and Databricks Apps forwards their identity to the app
(the `x-forwarded-email` header). There is **no separate login screen and no user
list to maintain inside the app.** That identity is what keeps each person's chat
history private (everyone sees only their own conversations).

The app calls the models and reads/writes data using the **app's own service
principal**, not the end user's credentials. So a business user does not need any
direct grant on the catalog, tables, or model endpoints, the service principal
(granted by `setup_notebook`) handles all of that.

### Do you need to set up Unity Catalog groups first?
No app-specific groups are required. You use whatever workspace users/groups you
already have. The only mandatory access setup is:
- The **service principal grants**, done automatically by `scripts/setup_notebook`.
- The **serving endpoints** must be query-able by the service principal. The
  built-in Databricks foundation-model endpoints are query-able by default, so
  normally there's nothing to do. Only a custom or external endpoint would need a
  `CAN QUERY` grant to the app's service principal.

### How business users get access (and get onboarded)
1. The person must be a **user in your workspace** (normally provisioned from your
   identity provider via SSO/SCIM, this is your existing Databricks setup, not
   something the app manages).
2. On the app's page, go to **Permissions** and grant **Can Use** to the user or,
   better, to a **group** of business users.
3. Send them the app URL. The first time they click it, SSO signs them in and
   they can use it immediately. History and personal state are created on first
   use. **There is no per-user setup.**

That's the whole onboarding flow: grant `Can Use` to a group, share the link.

### Restricting which models a user sees (optional)
This is **not** done with endpoint permissions (the service principal makes the
calls, so endpoint ACLs don't gate individual users). Instead, add an
`allowed_groups` list to a model in `config/app.json` (see "Customizing" above).
Only users in those workspace groups see and can use that model. This requires
**user authorization enabled** on the app so the app can read the user's groups,
and it **fails open** if it can't (the model is shown rather than hidden), so a
misconfiguration never locks anyone out.

---

## Customizing the app (no coding needed)

Everything here is edited in **`config/app.json`** in your workspace folder, then
you redeploy the app (Step 5).

### Add or change a model
Find the `models` list. Each entry looks like:
```json
{ "id": "claude-opus", "label": "Claude Opus 4.8", "endpoint": "databricks-claude-opus-4-8" }
```
- `id` , short internal name, no spaces.
- `label` , what users see in the dropdown. **Put the version here** so it's unambiguous.
- `endpoint` , the **exact serving-endpoint name in your workspace**. Find names under **Compute -> Serving**.
- **Add a model:** copy a line, change the three fields. **Remove:** delete its line. **Upgrade:** change `endpoint` (and `label`).

A model only works if its `endpoint` actually exists in your workspace.

**Restrict a model to certain groups (optional).** Add an `allowed_groups` list:
```json
{ "id": "claude-opus", "label": "Claude Opus 4.8", "endpoint": "databricks-claude-opus-4-8",
  "allowed_groups": ["bi-team", "exec"] }
```
Then only users in `bi-team` or `exec` see and can use that model; everyone else
won't see it in the dropdown and is blocked from calling it. Models with no
`allowed_groups` are available to everyone (the default).

This is **off by default and safe**: with no `allowed_groups` set, nothing
changes and there's zero overhead. For the restriction to actually take effect,
the app must be able to read each user's groups, which requires **user
authorization enabled** on the app (add the `serving.serving-endpoints` user-auth
scope). If groups can't be read, the app **fails open** (shows the model) so no
one is ever locked out by accident.

### Add a persona
A persona is a saved instruction that sets how the assistant behaves. Find the
`personas` list and add:
```json
{ "id": "grant_writer", "label": "Grant writer",
  "system": "You are an expert grant writer. Use a formal tone with clear aims and significance." }
```
- `id` = short name, `label` = dropdown text, `system` = the instruction the model follows.
- Delete an entry to remove a persona. (Personas don't change which model runs, only its behavior.)

### Change the name / logo (branding)
Edit the `branding` block (`name`, `tagline`, `logo`). To use your own logo, add
the image file under `client/public/logos/` and point `logo` at it (e.g.
`/logos/acme.svg`); changing the logo image means rebuilding the frontend (see
the CLI path note), but changing `name`/`tagline` does not.

### After any change
If you're using a Git folder, commit/sync your edits; then **Deploy** the app
again (Step 5). Models and personas are read from config at startup, so a
redeploy/restart picks them up. If you added a brand-new catalog/volume name in
the `uc` block, re-run `scripts/setup_notebook` so it gets created and granted.

---

## Optional: deploy with the CLI instead

If you'd rather automate from your own machine, the same app deploys via the
Databricks CLI. You need the CLI installed and authenticated
(`databricks auth login --host https://YOUR-WORKSPACE... -p myprofile`), plus
Python, and Node.js if you change the frontend.

```bash
git clone <this-repo-url> genai-chat
cd genai-chat
# edit config/app.json and app.yaml as in Step 2

databricks apps create genai-chat -p myprofile
python scripts/setup.py --app-name genai-chat -p myprofile      # CLI version of the setup notebook

databricks sync . /Workspace/Users/YOUR_EMAIL/genai-chat -p myprofile
databricks apps deploy genai-chat --source-code-path /Workspace/Users/YOUR_EMAIL/genai-chat -p myprofile
databricks apps get genai-chat -p myprofile                     # prints the app URL
```

A prebuilt frontend is committed under `client/out`, so you only need Node.js
(`cd client && npm install && npm run build`) if you change the UI.

---

## Troubleshooting
- **Site shows `{"detail":"Not Found"}`** , the frontend (`client/out`) didn't make it into the deployment. It's committed in the repo; make sure your source folder includes it, then redeploy.
- **A model errors with 403 / not authorized** , the app's service principal (or the user) doesn't have `CAN QUERY` on that endpoint. Grant it under Compute -> Serving -> the endpoint -> Permissions.
- **A model errors with "not found"** , the `endpoint` name in `config/app.json` doesn't match a real endpoint in your workspace. Fix it (Step 2).
- **SQL/permission errors in the setup notebook** , make sure the account running it can create a catalog, and that the warehouse id is one you can use.
- **Check app status / logs** , on the app page, or open `{app-url}/logz` in a browser.
