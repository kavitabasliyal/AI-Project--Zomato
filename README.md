# NammaCrave

NammaCrave ranks Bangalore restaurants from a cleaned Zomato catalog. You pick a neighbourhood, a budget, a minimum rating, and a craving. The app filters the catalog first, then asks a language model to order a short list and explain each pick. Restaurant names, cuisines, ratings, and cost for two always come from the catalog.

Live site: [https://ai-project-zomato.vercel.app/](https://ai-project-zomato.vercel.app/)

## Try it

1. Choose a neighbourhood, such as Indiranagar.
2. Set a budget and a minimum rating. The rating slider starts at 3.5.
3. Tap a cuisine under **What's on your mind**, or leave it on Anything.
4. Type a mood, such as `late night dosa, quick service`, and choose **Rank shortlist**.

A matching search returns named restaurants with rating, cost for two, and a short explanation. If nothing in that neighbourhood survives the filters, the page stays empty and names the filters. If the language model is unavailable, the page still shows a catalog ranking and says so.

Saved restaurants stay in the browser only.

## Run locally

Python 3.12.

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt -r requirements-dev.txt
copy .env.example .env
```

Put a Groq API key in `LLM_API_KEY`. The other values in `.env.example` already match the live app. The key is optional for tests and for the catalog fallback.

```bash
pytest
uvicorn app.main:app --reload
```

Open [http://127.0.0.1:8000/](http://127.0.0.1:8000/). `GET /health` reports whether the catalog loaded.

The serving catalog is already in `data/catalog/`. Rebuild it only after a cleaning change:

```bash
python -m app.ingestion.build_catalog
```

That command downloads the Hugging Face dataset `ManikaSaini/zomato-restaurant-recommendation` into `data/raw/`, which stays out of git.

Streamlit is a separate local page:

```bash
streamlit run app/streamlit_app.py
```

## Layout

| Path | Role |
| --- | --- |
| `web/` | Page served by the API |
| `app/` | Catalog, retrieval, language-model client, and FastAPI app |
| `data/catalog/` | `restaurants.parquet` and `metadata.json` |
| `tests/` | Unit tests. They do not call the network. |
| `Docs/` | Problem statement, architecture, and deployment notes |
