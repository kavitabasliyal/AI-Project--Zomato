# Deployment plan

Deploy NammaCrave on Vercel from [AI-Project--Zomato](https://github.com/kavitabasliyal/AI-Project--Zomato). Vercel runs the FastAPI app in `app/main.py` as one Python function. That function serves the web page and the API on the same origin.

The Streamlit UI stays a local tool. Vercel does not host a long-running Streamlit process.

```mermaid
flowchart LR
    browser["Browser"] --> vercel["Vercel function<br/>app/main.py"]
    vercel --> catalog["data/catalog<br/>parquet and metadata"]
    vercel --> llm["LLM API<br/>OpenAI-compatible"]
```

## What ships

| Piece | Role on Vercel |
| --- | --- |
| `app = create_app()` in `app/main.py` | Entrypoint Vercel loads. FastAPI is already a dependency, so the FastAPI preset applies. |
| `web/` | Home page, CSS, script, and font, served by the existing `FileResponse` routes. |
| `data/catalog/restaurants.parquet` and `metadata.json` | Serving catalog. About 3.2 MB. Loaded into memory when the function starts. |
| `LLM_API_KEY` and related settings | Read from Vercel environment variables. `pydantic-settings` uses the process environment when `.env` is absent. |

The page already calls `/health`, `/api/options`, and `/api/recommendations` on the same host. No frontend URL change is required.

## What stays out

| Piece | Why |
| --- | --- |
| `.env` | Holds the API key. Set the same names in the Vercel project instead. |
| `data/raw/` | Hugging Face download used only while building the catalog. |
| Streamlit | Separate local UI. Not part of this deployment. |
| `datasets`, `streamlit`, `pytest` | Not needed to serve a request. They inflate the function bundle. |
| Tests, `.venv`, `.pytest_cache`, `Docs/` | Not read at runtime. |

The uncompressed Python bundle limit is 500 MB. `pandas` and `pyarrow` are required and already large. Keep the runtime dependency list to what a request uses: `pandas`, `pyarrow`, `fastapi`, `pydantic`, `pydantic-settings`, and `httpx`. `uvicorn` is unused on Vercel because the platform calls the ASGI app directly.

## Before the first deploy

### 1. Pin Python 3.12

Add a `.python-version` file at the repo root containing `3.12`. That matches the local interpreter. If the file is missing, Vercel also defaults to 3.12, but the pin keeps later builds from moving.

### 2. Give Vercel a runtime-only dependency list

Vercel installs `requirements.txt` as the function dependencies. Split the file:

- `requirements.txt` lists only the runtime packages above.
- `requirements-dev.txt` lists `datasets`, `uvicorn`, `streamlit`, and `pytest` for local catalog builds and tests.

Local setup becomes:

```bash
pip install -r requirements.txt -r requirements-dev.txt
```

### 3. Put the built catalog in Git

`data/catalog/` is gitignored, and a Git deployment only receives committed files. Without the catalog, `/health` returns `catalog_loaded: false` and the API returns 503.

Build it locally if `data/catalog/restaurants.parquet` is missing:

```bash
python -m app.ingestion.build_catalog
```

Stop ignoring the two serving files. Keep ignoring `data/raw/`. Commit:

- `data/catalog/restaurants.parquet`
- `data/catalog/metadata.json`

The filesystem on Vercel is read-only aside from `/tmp`. The app only reads the catalog, so that is fine. Do not rebuild the catalog inside the function.

### 4. Add `vercel.json`

Key the function block on the entrypoint file, not on an `/api` route. Sixty seconds covers the 30-second LLM timeout plus catalog work. Hobby allows up to 300 seconds, so 60 is inside the plan limit.

```json
{
  "$schema": "https://openapi.vercel.sh/vercel.json",
  "functions": {
    "app/main.py": {
      "maxDuration": 60,
      "excludeFiles": "{tests/**,**/.venv/**,**/.pytest_cache/**,data/raw/**,Docs/**}"
    }
  }
}
```

Leave `web/` and `data/catalog/` out of `excludeFiles`. The page routes read those files from disk inside the function.

## Deploy

1. Commit the pin, the slimmer `requirements.txt`, `vercel.json`, and the catalog. Push `main` to GitHub.
2. In Vercel, choose **Add New → Project** and import `kavitabasliyal/AI-Project--Zomato`.
3. Set the root directory to the repository root. Framework preset: **FastAPI**. Do not set an output directory or a custom build command.
4. Add environment variables for Production and Preview:

| Name | Value |
| --- | --- |
| `LLM_BASE_URL` | `https://api.groq.com/openai/v1`, or another OpenAI-compatible host |
| `LLM_API_KEY` | The provider key. Never commit this. |
| `LLM_MODEL` | `openai/gpt-oss-120b`, unless the host expects a different id |
| `LLM_TIMEOUT_SECONDS` | `30` |
| `LLM_TEMPERATURE` | `0.2` |
| `CANDIDATE_LIMIT` | `15` |
| `TOP_K` | `5` |

5. Deploy. The first deployment of a new project goes to production.

Install the Vercel CLI at 48.1.8 or newer if you want a deploy from the machine as well: `vercel deploy` for a preview, `vercel deploy --prod` after the preview looks right. Git push to `main` is enough once the project is linked.

## Check the deployment

Open the deployment URL and walk the page the way a visitor would.

- `GET /health` returns `catalog_loaded: true` and a restaurant count near 12,494.
- The neighbourhood list is filled, and **What's on your mind?** shows cuisine tiles.
- Ranking a shortlist returns named restaurants with rating and cost for two. Names come from the catalog.
- With a valid `LLM_API_KEY`, the shortlist includes explanations. If the key is missing or the model call fails, the page still shows a catalog ranking and says the language model was unavailable.
- Discover, Shortlist, and Saved still switch without a reload. Saved restaurants stay in the browser only.

If `/health` says the catalog is missing, the parquet file was not in the deployment. If the function crashes on import, the runtime install is still pulling `datasets` or another package that does not fit the bundle.

## After it is live

- Change model or timeout values in Vercel environment variables, then redeploy. The function reads them at startup.
- A new catalog build has to be committed and pushed. The live function cannot write `data/catalog/`.
- To roll back, promote the previous successful deployment in the Vercel dashboard.
