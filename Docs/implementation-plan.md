# Implementation plan

Phase-wise build of the restaurant recommender in [ProblemStatement.md](ProblemStatement.md), following [architecture.md](architecture.md).

Each phase ends with something you can run or test. Later phases call the earlier ones. They do not re-clean the raw dataset on a request, and they do not let the model invent name, cuisine, rating, or cost.

```mermaid
flowchart LR
    p0["0 Scaffold"] --> p1["1 Parsers"]
    p1 --> p2["2 Dedupe and snippets"]
    p2 --> p3["3 Catalog build"]
    p3 --> p4["4 Catalog store"]
    p4 --> p5["5 Retrieval"]
    p5 --> p6["6 LLM contract"]
    p6 --> p7["7 Recommendation service"]
    p7 --> p8["8 HTTP API"]
    p7 --> p9["9 Streamlit UI"]
    p8 --> p10["10 End to end"]
    p9 --> p10
```

| Phase | Delivers | Problem-statement step |
| --- | --- | --- |
| 0 | Project skeleton and typed models | Setup |
| 1 | Field parsers | Data ingestion |
| 2 | One row per restaurant, short snippets | Data ingestion |
| 3 | `restaurants.parquet` and `metadata.json` | Data ingestion |
| 4 | In-memory catalog lookups | Integration layer |
| 5 | Filter, relax, and score | Integration layer |
| 6 | Prompt, JSON parse, LLM client | Integration layer |
| 7 | Rank, explain, summarize, fallback | Recommendation engine |
| 8 | HTTP API | Output, for clients and tests |
| 9 | Preference form and cards | User input and output display |
| 10 | Full local run | All of the above |

Leave these for after phase 10. The architecture lists them as later extensions: SQLite search history, "similar to this restaurant", an embedding ranker, and swapping the LLM host. `LLM_BASE_URL` already allows another OpenAI-compatible host without a code change.

## Phase 0 — Scaffold

**Goal.** A Python package that imports, with settings and the result types the rest of the plan fills in.

**Build**

- `requirements.txt` with `datasets`, `pandas`, `pyarrow`, `fastapi`, `uvicorn`, `streamlit`, `pydantic`, `pydantic-settings`, `httpx`, and `pytest`.
- `.env.example` with `LLM_BASE_URL=https://api.groq.com/openai/v1`, `LLM_API_KEY`, `LLM_MODEL=openai/gpt-oss-120b`, `LLM_TIMEOUT_SECONDS=30`, `LLM_TEMPERATURE=0.2`, `CANDIDATE_LIMIT=15`, and `TOP_K=5`.
- `.gitignore` for `.env`, `.venv/`, `data/raw/`, and `data/catalog/`.
- `app/config.py` loading those settings from the environment.
- `app/models.py` with `Preferences`, `Restaurant`, `Card`, and `RecommendationResult` as specified in the architecture.
- Empty packages: `app/catalog`, `app/ingestion`, `app/retrieval`, `app/llm`, and `tests`.

**Done when**

- `pip install -r requirements.txt` succeeds in a Python 3.11 virtual environment.
- `Preferences` rejects a rating outside 0 to 5 and notes longer than 280 characters.

## Phase 1 — Parsers

**Goal.** Turn raw Zomato strings into typed fields. No network.

**Build** `app/ingestion/clean.py`:

- Rating: `4.1/5` becomes 4.1. `NEW`, `-`, blank, and values outside 0 to 5 become missing.
- Cost: `1,200` becomes 1200. Unparseable values stay missing.
- Votes: int, missing becomes 0.
- Cuisines and dishes: split on comma, strip, drop empties.
- `Yes` / `No` become booleans.
- Names: repair a value when a Latin-1/UTF-8 round trip is readable. Keep the original otherwise.

**Tests** in `tests/test_clean.py` for the cases above.

**Done when** `pytest tests/test_clean.py` passes on a hand-built table.

## Phase 2 — Dedupe and review snippets

**Goal.** Collapse duplicate listings and keep only short review text.

**Build**

- `app/ingestion/dedupe.py`. Group by normalized name plus normalized address. Keep the row with the most votes. Union cuisines, dishes, `listed_in(type)`, and `listed_in(city)`. Keep the higher rating. Keep a non-null cost and the true flag when any row has it. Id is the first 16 hex characters of SHA-256 over `lower(name)|lower(address)`.
- `app/ingestion/snippets.py`. Parse the stringified review pairs, drop the `RATED` prefix, keep the two highest-rated snippets, and cut each at 240 characters. Cap dishes at 8.

**Tests** in `tests/test_dedupe.py`: three rows for one name and address become one restaurant, cuisines and listing types union, and the highest vote count wins. Assert the id is stable across runs.

**Done when** those tests pass without downloading Hugging Face. Phone numbers and full `reviews_list` are absent from the deduped frame.

## Phase 3 — Catalog build

**Goal.** One offline command that writes the serving database.

**Build**

- `app/ingestion/load.py` loads the `train` split of `ManikaSaini/zomato-restaurant-recommendation`.
- `app/ingestion/build_catalog.py` runs load, clean, drop rows with no name, dedupe, snippets, then budget tertiles of non-null `cost_for_two`.
- Write `data/catalog/restaurants.parquet` and `data/catalog/metadata.json` by writing temp files and then replacing them.
- `metadata.json` stores sorted locations, cuisine tokens with counts, budget band edges, row counts, and the build time.
- Print raw rows, unique restaurants, missing-rating count, missing-cost count, and the three rupee cuts.

**Done when**

```text
python -m app.ingestion.build_catalog
```

exits 0, both catalog files exist, and a second run replaces them. A failed download leaves the previous files in place. The location list is Bangalore neighbourhoods such as Banashankari, not the cities Delhi and Bangalore.

## Phase 4 — Catalog store

**Goal.** One process loads the catalog once and answers lookups.

**Build** `app/catalog/store.py`:

- Load Parquet at startup.
- Look up a restaurant by id.
- Expose locations, cuisines, and budget bands from `metadata.json`.
- Raise a clear error when the Parquet file is missing, including the build command.

**Done when** a small script or test loads the catalog from phase 3 and returns a restaurant by id, plus the form option lists.

## Phase 5 — Retrieval

**Goal.** Preferences become a shortlist of at most 15 restaurants. The model is not called here.

**Build**

- `app/retrieval/filter.py` applies locality, cuisine intersection, minimum rating, and budget together.
- Relax in this order, stopping when the pool reaches `CANDIDATE_LIMIT`: cuisine substring match, drop cuisine, lower the minimum rating by 0.3 once, then allow one neighbouring budget band. Record each step that runs. Never drop locality. An empty pool stays empty.
- `app/retrieval/score.py` sorts by `(rating or 0) * log(1 + votes) + soft_bonus`, with the bonuses in the architecture, capped at 0.4.

**Tests** in `tests/test_filter.py` on a tiny frame: locality, cuisine intersection, rating floor, budget edges, cuisine widening before locality is abandoned, and a soft bonus that does not leapfrog a large rating gap.

**Done when** those tests pass and a Banashankari plus Italian query returns only matching ids from the fixture.

## Phase 6 — LLM contract

**Goal.** A prompt and a parser with a fake model. A live Groq API key is not required for the tests.

**Build**

- `app/llm/prompt.py` builds the system and user messages from `Preferences`, the compact candidates, and `top_k`. Cap dishes at five in the prompt. Include one snippet. Omit address, URL, and phone.
- `app/llm/client.py` calls Groq's OpenAI-compatible chat endpoint (`LLM_BASE_URL=https://api.groq.com/openai/v1`), asks for a JSON object, and retries once on timeout, HTTP error, or invalid JSON. Default `LLM_MODEL` is `openai/gpt-oss-120b`.
- `app/llm/parse.py` keeps known ids, drops duplicates and unknown ids, caps summary and explanation length, fills a shortfall from the deterministic order, and cuts to `TOP_K`.

**Tests**

- `tests/test_parse.py` for unknown ids, duplicates, shortfall fill, and length caps.
- A prompt snapshot test: the prompt contains candidate ids and omits phone numbers and raw `reviews_list`.

**Done when** `pytest tests/test_parse.py` passes and the client can be constructed from `.env` (Groq base URL, API key, and model) without calling the network in tests.

## Phase 7 — Recommendation service

**Goal.** One function runs the request path in the architecture sequence diagram.

**Build** `app/service.py` with `RecommendationService.recommend`:

1. Reject an unknown locality or cuisine before any model call.
2. Filter, relax, and score.
3. If the pool is empty, return an empty list and a summary that states the filters. Do not call the model.
4. Otherwise prompt, complete, and parse.
5. Hydrate cards from the catalog. Name, cuisines, rating, and cost come from the catalog. The explanation and summary come from the model.
6. If the client fails after its one retry, or no known ids remain, return the deterministic top `TOP_K` with `used_fallback` true and the template explanation from the architecture.

**Tests** in `tests/test_service.py` with a fake client: valid JSON puts catalog facts on the card, and a client that raises sets `used_fallback`.

**Done when** those tests pass and a recommendation never displays a rating or cost that was not on the catalog row.

## Phase 8 — HTTP API

**Goal.** The same service is available over HTTP.

**Build** `app/main.py`:

| Method | Path | Result |
| --- | --- | --- |
| `GET` | `/health` | catalog loaded flag and restaurant count |
| `GET` | `/api/options` | locations, cuisines, budget bands |
| `POST` | `/api/recommendations` | `Preferences` in, `RecommendationResult` out |

Status codes: 422 for an unknown locality or cuisine, 503 when the catalog is missing, 200 with an empty list when filters match nothing, and 200 with `used_fallback: true` when the model fails.

**Done when**

```text
uvicorn app.main:app --reload
```

serves `/health`, and a POST with a catalog locality returns five cards or a clear empty summary.

## Phase 9 — Streamlit UI

**Goal.** A person can enter preferences and read the cards described in the problem statement.

**Build** `app/streamlit_app.py`, one page:

1. Load options from the catalog at startup. If the Parquet file is missing, show the build command and do not call the model.
2. Locality select, required.
3. Budget select: Low, Medium, High, and Any, with the rupee cuts from metadata.
4. Cuisine multi-select. Empty means any.
5. Minimum rating slider, 0 to 5, step 0.1, default 3.5.
6. Additional preferences text area, 280 characters.
7. Submit calls `RecommendationService.recommend`.
8. Show relaxation notes, the summary, then cards in rank order. Each card shows the linked name, cuisine, rating with vote count, cost label, address, and the explanation.

**Done when** `streamlit run app/streamlit_app.py` shows neighbourhoods from the catalog, accepts a note such as "family-friendly", and renders name, cuisine, rating, estimated cost, and an explanation.

## Phase 10 — End to end

**Goal.** The local run in the architecture works on this machine, including the failure path.

**Check**

1. `pytest` passes. Unit tests still do not download Hugging Face.
2. `python -m app.ingestion.build_catalog` prints counts and rupee cuts.
3. Streamlit: locality Banashankari, cuisine Italian or Chinese, minimum rating 3.5, a short note. Five cards, or fewer only when the summary says the filters left a smaller pool.
4. Card facts match the catalog row for that id.
5. Stop the LLM or use a bad API key. The page still returns cards, and `used_fallback` is true.
6. `GET /health` and `POST /api/recommendations` agree with the Streamlit result for the same preferences.

**Done when** those six checks pass. That is the first build. Search history, similar-restaurant, and an embedding ranker stay out of this phase.

## Suggested order of work

```text
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
pytest
python -m app.ingestion.build_catalog
streamlit run app/streamlit_app.py
uvicorn app.main:app --reload
```

Run `pytest` at the end of phases 1, 2, 5, 6, and 7. Run the catalog build once, at the end of phase 3, and again only when cleaning rules change. Fill `.env` before phase 10. Phases 1 through 7 should pass with a fake LLM client.
