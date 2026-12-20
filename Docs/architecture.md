# Architecture

Build plan for the [Zomato restaurant recommendation problem](ProblemStatement.md).

The application loads the public Zomato Bangalore dataset, turns it into a cleaned catalog, filters that catalog from the user's preferences, and asks a large language model to rank a short candidate list and explain each choice. Names, cuisines, ratings, and costs shown on screen always come from the catalog. The model supplies rank order, explanations, and an optional summary.

## 1. System architecture

```mermaid
flowchart TB
    user(["User"])

    subgraph channels [Channels]
        ui["Streamlit UI"]
        api["FastAPI"]
    end

    subgraph httpApi [HTTP API]
        getHealth["GET /health"]
        getOptions["GET /api/options"]
        postRec["POST /api/recommendations"]
    end

    subgraph engine [AI recommendation engine]
        service["RecommendationService"]
        retrieve["Candidate retriever"]
        prompt["Prompt builder"]
        llmClient["LLM client"]
        hydrate["Catalog hydrator"]
    end

    subgraph stores [Catalog database]
        parquet[("restaurants.parquet")]
        metadata[("metadata.json")]
    end

    subgraph integrations [External integrations]
        hf["Hugging Face Datasets"]
        llmApi["OpenAI-compatible LLM API"]
    end

    subgraph ingest [Ingestion]
        builder["build_catalog"]
    end

    user -->|"preferences"| ui
    user -->|"HTTP"| api
    ui -->|"Preferences"| service
    api --> getHealth
    api --> getOptions
    api --> postRec
    getHealth -->|"catalog status"| parquet
    getOptions -->|"form options"| metadata
    postRec -->|"Preferences JSON"| service
    service --> retrieve
    retrieve -->|"filter and score"| parquet
    retrieve -->|"top 15 candidates"| prompt
    prompt --> llmClient
    llmClient -->|"chat completion JSON"| llmApi
    llmApi -->|"ranks and explanations"| hydrate
    hydrate -->|"join restaurant ids"| parquet
    hydrate -->|"5 cards"| ui
    hydrate -->|"RecommendationResult"| postRec
    hf -->|"train split download"| builder
    builder -->|"atomic write"| parquet
    builder -->|"form options"| metadata
```

Solid arrows are the request path. The Hugging Face arrow runs only when the catalog is built. The cylinder nodes are the serving database: one Parquet table of restaurants and one JSON file of form options. There is no separate SQL server. The recommendation engine reads that database, sends a short candidate list to the LLM API, and copies name, cuisine, rating, and cost back from Parquet onto each card.

| Piece | Role |
| --- | --- |
| Streamlit UI | Preference form and result cards. |
| FastAPI | `GET /health`, `GET /api/options`, `POST /api/recommendations`. |
| RecommendationService | Owns filter, prompt, parse, and card assembly. |
| Catalog database | `restaurants.parquet` plus `metadata.json`. Built offline. |
| Hugging Face Datasets | Source of the Zomato train split. External, build time only. |
| LLM API | Ranks 12 to 15 candidates and writes explanations. External, request time. |

## 2. Scope

**In scope**

- One local application a single user can run.
- Offline catalog build from [ManikaSaini/zomato-restaurant-recommendation](https://huggingface.co/datasets/ManikaSaini/zomato-restaurant-recommendation).
- Preference form: locality, budget band, cuisine, minimum rating, and a free-text note such as family-friendly or quick service.
- Top recommendations with restaurant name, cuisine, rating, estimated cost, and an AI-written explanation.
- A deterministic backup ranking when the model is unavailable or returns an unusable answer.

**Dataset boundary**

The Hugging Face dataset has about 51,700 rows and 17 columns, and the raw files are about 574 MB because `reviews_list` is large. Every listing is a Bangalore restaurant. `location` is a neighbourhood, about 93 values such as Banashankari or Basavanagudi. `listed_in(city)` is a Bangalore listing area, about 30 values. The examples "Delhi" and "Bangalore" in the problem statement are not city rows. The location control lists neighbourhoods from the cleaned catalog.

The serving catalog keeps at most two short review snippets per restaurant. Phone numbers stay out of the prompt and the results view. Full review text and menu dumps stay out of the runtime path.

## 3. Design rules

```mermaid
flowchart TB
    subgraph offline [Offline catalog build]
        raw["51.7k raw rows"] --> clean["Clean types"]
        clean --> dedupe["One row per restaurant"]
        dedupe --> mine["Snippets and budget bands"]
        mine --> files["Parquet and metadata.json"]
    end

    subgraph online [Online recommendation]
        form["Preferences"] --> filter["Hard filters"]
        filter --> short["Top 15 by score"]
        short --> model["LLM rank and explain"]
        model --> cards["5 cards"]
    end

    files --> filter
```

1. **Retrieve, then reason.** Filters and a numeric score select 12 to 15 candidates. The model ranks those candidates. It does not scan the full catalog.
2. **Facts stay in the catalog.** The model returns restaurant ids and prose. The UI joins those ids back to catalog rows for name, cuisine, rating, and cost.
3. **Hard preferences are filters. Soft preferences are evidence.** Locality, budget, cuisine, and minimum rating remove rows. "Family-friendly" or "quick service" have no dedicated columns, so they add a small retrieval bonus and must be backed by a catalog field in the explanation: `rest_type`, `book_table`, `online_order`, `listed_in(type)`, dishes, or a review snippet.
4. **One service, two doors.** Streamlit and FastAPI both call `RecommendationService`.
5. **Clean once.** Ingestion is a batch job. Requests read Parquet.

## 4. Catalog build

```mermaid
flowchart TD
    start(["python -m app.ingestion.build_catalog"]) --> load["Load train split from Hugging Face"]
    load --> parse["Parse rating, cost, flags, lists"]
    parse --> drop["Drop rows with no name"]
    drop --> group["Group by normalized name and address"]
    group --> merge["Keep highest votes and union cuisines"]
    merge --> snip["Keep 2 review snippets and cap dishes at 8"]
    snip --> bands["Budget tertiles from cost_for_two"]
    bands --> temp["Write temp Parquet and temp metadata"]
    temp --> swap["Replace catalog files"]
    swap --> done(["Print row counts and rupee cuts"])
```

### Source columns

| Source column | Serving use |
| --- | --- |
| `name` | Display name. Dedup key, with address. |
| `address` | Dedup key. Shown on the card. |
| `url` | Link on the card. Query string stripped before dedup. |
| `location` | Hard filter. Form options. |
| `listed_in(city)` | Extra area labels after dedup. A restaurant matches when the selected locality is one of these areas. |
| `cuisines` | Split into a list. Hard filter. Display. |
| `approx_cost(for two people)` | Integer rupee cost. Budget filter and display. |
| `rate` | Parsed from values such as `4.1/5`. `NEW`, `-`, and blanks become missing. |
| `votes` | Integer. Used in the deterministic score. |
| `rest_type` | Soft-preference evidence: Quick Bites, Casual Dining, Cafe. |
| `online_order`, `book_table` | Booleans. Soft-preference evidence. |
| `dish_liked` | Short dish list, capped in the prompt. |
| `listed_in(type)` | Merged across duplicate rows: Delivery, Dine-out, Buffet, Cafes, and so on. |
| `reviews_list` | Mined into at most two snippets during the build, then dropped. |
| `menu_item`, `phone` | Left out of the serving catalog. |

### Cleaning rules

- Strip whitespace. Treat `nan`, `null`, and empty strings as missing.
- Cost: remove commas and non-digits, parse to int. Unparseable costs stay missing and fail a budget filter.
- Rating: read the leading number from `4.1/5`. Values outside 0 to 5 become missing.
- Votes: int. Missing becomes 0.
- Cuisines and dishes: split on comma, strip, drop empties.
- Yes/No flags: `Yes` is true.
- Repair a name when a Latin-1/UTF-8 round trip is readable. Otherwise keep the original.
- Review snippets: parse the stringified list of rating and text pairs, drop the `RATED` prefix, keep the two highest-rated snippets, and cut each at 240 characters.

### Deduplication

The same restaurant is listed once per `listed_in(type)` and `listed_in(city)`, so 51,700 rows are fewer places. Group by normalized name plus normalized address. Within a group:

- Keep the row with the highest vote count as the base.
- Union cuisines, dishes, `listed_in(type)`, and `listed_in(city)`.
- Keep the higher rating when both exist.
- Keep a non-null cost, online-order flag, and book-table flag when any row has one.

Stable id: first 16 hex characters of SHA-256 over `lower(name)|lower(address)`.

### Budget bands

Bands are tertiles of non-null `cost_for_two`, computed once at build time and stored in `metadata.json`. The form shows the resulting rupee ranges, for example "Low · up to ₹X", "Medium · ₹X–₹Y", "High · above ₹Y". A row with a missing cost is excluded when the user sets a budget.

### Serving record

```text
Restaurant
  id                 string
  name               string
  url                string
  address            string
  location           string
  listed_areas       list of strings
  cuisines           list of strings
  cost_for_two       int or null
  rating             float or null
  votes              int
  rest_type          string or null
  online_order       bool
  book_table         bool
  dishes             list of strings, capped at 8
  listed_types       list of strings
  review_snippets    0 to 2 strings, each at most 240 characters
```

### Files

```text
data/catalog/restaurants.parquet
data/catalog/metadata.json     locations, cuisines, budget cuts, counts, build time
data/raw/                      Hugging Face cache
```

`metadata.json` drives the form: sorted locations, cuisine tokens with counts, budget band edges, and row counts. Those counts are raw rows, unique restaurants, and rows dropped for a missing name.

The build writes temp files and then replaces the catalog, so a failed download leaves the previous catalog in place. Re-running the command replaces the catalog. The first Streamlit launch shows the build command when the Parquet file is absent. It does not download the dataset in the middle of a recommendation click.

## 5. Request path

```mermaid
sequenceDiagram
    actor User
    participant UI as Streamlit or API
    participant Svc as RecommendationService
    participant Cat as Catalog
    participant LLM as LLM API

    User->>UI: locality, budget, cuisine, min rating, note
    UI->>Svc: Preferences
    Svc->>Cat: filter, relax, score
    Cat-->>Svc: up to 15 candidates
    alt pool is empty
        Svc-->>UI: empty result, no model call
    else candidates exist
        Svc->>LLM: preferences plus compact candidates
        alt valid JSON with known ids
            LLM-->>Svc: summary, ranks, explanations
        else timeout or bad JSON after one retry
            Svc->>Svc: deterministic top 5 and template text
        end
        Svc->>Cat: hydrate ids
        Svc-->>UI: RecommendationResult
    end
    UI-->>User: summary and cards
```

`TOP_K` is 5. `CANDIDATE_LIMIT` is 15.

### Preferences

```text
Preferences
  location            string, required, must be a catalog locality
  budget              low, medium, high, or empty
  cuisines            catalog cuisine tokens, empty means any
  min_rating          float, default 3.5, range 0 to 5
  notes               optional, trimmed, max 280 characters
  include_unrated     bool, default false
```

An unknown locality or cuisine is rejected before any model call. Empty cuisine means any cuisine. Empty budget means any cost.

### Hard filters

Applied together:

1. `location` equals the selected locality, case-insensitive, or `listed_areas` contains that value.
2. If cuisines were selected, the restaurant's cuisine list intersects that set.
3. `rating` is at least `min_rating`. Missing ratings drop out unless `include_unrated` is set.
4. `cost_for_two` falls inside the selected band.

### Relaxation

If fewer than `CANDIDATE_LIMIT` rows survive, widen in this order and stop when the pool is large enough. Each step that runs is returned as a note, such as "Cuisine was widened" or "Minimum rating was lowered by 0.3".

```mermaid
flowchart TD
    prefs["Preferences"] --> hard["Apply all hard filters"]
    hard --> enough{"At least 15 rows?"}
    enough -->|yes| score["Score and take 15"]
    enough -->|no| step1["Cuisine substring match"]
    step1 --> check1{"Enough?"}
    check1 -->|yes| score
    check1 -->|no| step2["Drop cuisine filter"]
    step2 --> check2{"Enough?"}
    check2 -->|yes| score
    check2 -->|no| step3["Lower min rating by 0.3 once"]
    step3 --> check3{"Enough?"}
    check3 -->|yes| score
    check3 -->|no| step4["Allow one neighbouring budget band"]
    step4 --> check4{"Any rows?"}
    check4 -->|yes| score
    check4 -->|no| empty["Empty result. Locality stays fixed"]
    score --> promptNode["Send shortlist to the model"]
```

Locality is never dropped. An empty pool returns an empty result and does not call the model. The summary states the filters. Neighbouring budget means low also allows medium, high also allows medium, and medium allows both.

### Deterministic shortlist

When the pool is larger than `CANDIDATE_LIMIT`, sort descending by:

```text
score = (rating or 0) * log(1 + votes) + soft_bonus
```

`soft_bonus` is at most 0.4:

| Note contains | Bonus when |
| --- | --- |
| quick, fast, takeaway | `rest_type` contains Quick Bites, `listed_types` contains Delivery, or `online_order` is true. Plus 0.15, once. |
| family, group, kids | `book_table` is true, `listed_types` contains Buffet, or `rest_type` contains Casual Dining. Plus 0.15, once. |
| buffet | `listed_types` contains Buffet. Plus 0.10. |

This order is also the fallback ranking.

### Compact candidate

Address, URL, and phone stay off this payload. Dishes in the prompt are capped at five. One snippet is enough.

```json
{
  "id": "ab12cd34ef567890",
  "name": "Spice Elephant",
  "location": "Banashankari",
  "cuisines": ["Chinese", "North Indian", "Thai"],
  "cost_for_two": 800,
  "rating": 4.1,
  "votes": 787,
  "rest_type": "Casual Dining",
  "online_order": true,
  "book_table": false,
  "listed_types": ["Buffet", "Dine-out"],
  "dishes": ["Momos", "Thai Green Curry", "Paneer Tikka"],
  "review_snippets": ["Had been here for dinner with family."]
}
```

## 6. LLM contract

```mermaid
flowchart LR
    subgraph inMsg [Prompt]
        sys["System rules"]
        prefs2["Preferences and top_k"]
        cands["Candidate JSON"]
    end

    subgraph outMsg [Model JSON]
        summary["summary"]
        recs["recommendations"]
    end

    subgraph card [Card after hydrate]
        facts["Name, cuisine, rating, cost from catalog"]
        why["Explanation from the model"]
    end

    inMsg --> llm["LLMClient"]
    llm --> outMsg
    recs --> card
    catalog2[("Catalog")] --> facts
```

`LLMClient.complete(messages)` returns a string and is the only call site.

| Setting | Role |
| --- | --- |
| `LLM_BASE_URL` | OpenAI-compatible base URL |
| `LLM_API_KEY` | Bearer token, from the environment |
| `LLM_MODEL` | Model name |
| `LLM_TIMEOUT_SECONDS` | Default 30 |
| `LLM_TEMPERATURE` | Default 0.2 |

The request asks for a JSON object. On timeout, HTTP error, or invalid JSON, the client retries once. A second failure uses the deterministic shortlist and template explanations.

**System message**

- Rank only the supplied candidates.
- Return JSON only, matching the schema below.
- Copy every `restaurant_id` from the candidate `id` field.
- Write two or three sentences per explanation. Mention cuisine, cost, rating, votes, rest type, dishes, or a review snippet.
- For a soft preference in `notes`, cite a supporting field, or say the listing does not show evidence for it.
- Leave out invented discounts, opening hours, distance, and awards.

**User message:** the `Preferences` object, the candidate array, and `top_k`.

```json
{
  "summary": "One or two sentences comparing the set.",
  "recommendations": [
    {
      "restaurant_id": "ab12cd34ef567890",
      "rank": 1,
      "explanation": "Why this place fits these preferences."
    }
  ]
}
```

Validation:

- `summary` is a string of 1 to 600 characters. `recommendations` is an array.
- Each item has a known `restaurant_id`, an integer `rank`, and an `explanation` of 1 to 500 characters.
- Duplicate ids collapse to the first occurrence. Unknown ids are dropped.
- If fewer than `TOP_K` valid items remain, append the next deterministic candidates. Their explanation is: "Included from the catalog ranking because the model response omitted it. Rating {rating} from {votes} votes, about ₹{cost} for two."
- Sort by `rank`, then by deterministic score, and cut to `TOP_K`.

Fallback summary: "Ranked from rating and number of votes in the filtered catalog. The language model did not return a usable ranking."

Display fields are overwritten from the catalog after parsing: restaurant name, comma-separated cuisines, rating to one decimal or "Not rated", and cost as "₹{cost_for_two} for two" or "Cost not listed". The explanation and the summary are the model text.

## 7. Result model

```text
RecommendationResult
  summary          string
  relaxations      list of strings
  used_fallback    bool
  recommendations  list of Card

Card
  rank, id, name, url, address, location
  cuisines, rating, votes, cost_for_two, cost_label, explanation
```

## 8. Interfaces

### Streamlit

One page:

1. The form loads options from `metadata.json` at startup.
2. Locality: select box, required.
3. Budget: three bands plus "Any". Labels include the rupee cuts.
4. Cuisine: multi-select. Empty means any.
5. Minimum rating: slider from 0 to 5, step 0.1, default 3.5.
6. Additional preferences: text area with a 280-character limit.
7. Submit calls `RecommendationService.recommend`.
8. Results show relaxation notes, the summary, then cards in rank order. Each card shows the linked name, cuisine, rating with vote count, cost label, address, and the explanation.

```text
+---------------------------------------------+
| 1. Spice Elephant                      link |
| Chinese, North Indian, Thai                 |
| 4.1  ·  787 votes                           |
| ₹800 for two                                |
| Banashankari · address                      |
|                                             |
| AI explanation citing catalog fields.       |
+---------------------------------------------+
```

A missing catalog shows the build command and does not call the model.

### HTTP

| Method | Path | Body |
| --- | --- | --- |
| `GET` | `/api/options` | locations, cuisines, budget bands |
| `POST` | `/api/recommendations` | `Preferences` in, `RecommendationResult` out |
| `GET` | `/health` | catalog loaded flag and restaurant count |

| Condition | HTTP | Body |
| --- | --- | --- |
| Unknown locality or cuisine | 422 | field name |
| Catalog missing | 503 | build command |
| Empty pool after relaxation | 200 | empty recommendations and a summary that states the filters |
| LLM failure | 200 | `used_fallback: true` and deterministic cards |

## 9. Project layout

```mermaid
flowchart TB
    stream["streamlit_app.py"] --> serviceNode["service.py"]
    fastapi["main.py"] --> serviceNode
    serviceNode --> models["models.py"]
    serviceNode --> store["catalog/store.py"]
    serviceNode --> filt["retrieval/filter.py"]
    serviceNode --> scorer["retrieval/score.py"]
    serviceNode --> promptMod["llm/prompt.py"]
    serviceNode --> client["llm/client.py"]
    serviceNode --> parseMod["llm/parse.py"]
    store --> parquetNode[("restaurants.parquet")]

    build["ingestion/build_catalog.py"] --> loadMod["ingestion/load.py"]
    build --> cleanpy["ingestion/clean.py"]
    build --> dedupepy["ingestion/dedupe.py"]
    build --> snippy["ingestion/snippets.py"]
    build --> parquetNode

    config["config.py"] --> serviceNode
    config --> client
```

```text
app/
  main.py                      FastAPI app
  streamlit_app.py             UI entry point
  config.py                    settings
  models.py                    Preferences, Restaurant, Card, RecommendationResult
  service.py                   RecommendationService
  catalog/store.py             load Parquet, lookups, options
  ingestion/load.py            Hugging Face download
  ingestion/clean.py           parsers
  ingestion/dedupe.py
  ingestion/snippets.py        review mining
  ingestion/build_catalog.py   python -m app.ingestion.build_catalog
  retrieval/filter.py
  retrieval/score.py
  llm/client.py
  llm/prompt.py
  llm/parse.py
tests/
  test_clean.py
  test_dedupe.py
  test_filter.py
  test_parse.py
  test_service.py              fake LLM client
data/catalog/                  generated, gitignored
.env.example
requirements.txt
```

Libraries: `datasets`, `pandas`, `pyarrow`, `fastapi`, `uvicorn`, `streamlit`, `pydantic`, `pydantic-settings`, `httpx`, `pytest`.

| Concern | Choice |
| --- | --- |
| Language | Python 3.11+ |
| Tables | pandas for ingestion, PyArrow Parquet on disk |
| UI | Streamlit |
| HTTP | FastAPI over the same service |
| LLM | OpenAI-compatible Chat Completions, JSON response |
| Config | pydantic-settings and a `.env` file |
| Tests | pytest with a fake model client |

Locality, cuisine, budget, and rating are selective enough that this catalog does not need a separate SQL server for the first build. The Parquet file is the database the API and the engine read.

## 10. Failure behavior

```mermaid
flowchart TD
    req["Recommendation request"] --> cat{"Parquet present?"}
    cat -->|no| refuse["Show build command"]
    cat -->|yes| pool{"Any candidates?"}
    pool -->|no| emptyNode["Empty list, skip the model"]
    pool -->|yes| call["Call model"]
    call --> ok{"Valid ids?"}
    ok -->|yes| show["Hydrated cards"]
    ok -->|no| backup["Deterministic cards, used_fallback true"]
```

| Failure | Behavior |
| --- | --- |
| Hugging Face download fails | Build exits non-zero. The previous catalog stays because of the atomic replace. |
| Parquet missing at runtime | UI and API refuse recommendations and point at the build command. |
| Filter pool empty | Empty list, no model call, summary explains the filters. |
| Model timeout or bad JSON after one retry | Deterministic top `TOP_K`, `used_fallback` true, template explanations. |
| Model returns zero known ids | Same fallback. |

Logs include locality, budget, cuisine count, candidate ids, latency, and `used_fallback`. They omit the API key, phone numbers, and full prompts at info level.

## 11. Testing

| Test | Asserts |
| --- | --- |
| Rating parser | `4.1/5` becomes 4.1. `NEW`, `-`, and blank become missing. |
| Cost parser | `1,200` becomes 1200. Blanks become missing. |
| Dedupe | Three rows for one name and address collapse. Cuisines and listing types union. Votes pick the base row. |
| Filters | Locality, cuisine intersection, rating floor, and budget edges. |
| Relaxation | A too-strict cuisine widens before locality is abandoned. Locality stays fixed. |
| Score order | Higher rating and more votes sort first. A soft bonus cannot leapfrog a large rating gap. |
| Parser | Unknown ids dropped, duplicates collapsed, shortfall filled from the deterministic list, explanations length-capped. |
| Service | A fake client that returns valid JSON puts catalog facts on the card. A fake client that raises sets `used_fallback`. |
| Prompt | A fixed candidate list produces a prompt that contains ids and omits phone numbers and the raw `reviews_list`. |

Use a tiny hand-built table in tests. Do not download the Hugging Face dataset in unit tests.

## 12. Run locally

```text
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
python -m app.ingestion.build_catalog
streamlit run app/streamlit_app.py
uvicorn app.main:app --reload
```

`.env.example` lists `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`, `CANDIDATE_LIMIT=15`, and `TOP_K=5` with empty secrets.

The build command prints raw rows, unique restaurants, missing-rating count, missing-cost count, and the three rupee cuts.

## 13. Later extensions

These stay outside the first build. The service boundary leaves room for them.

- Remember recent searches in a local SQLite file.
- Add a "similar to this restaurant" action that reuses the retriever with that row's locality and cuisines.
- Swap the shortlist score for a small embedding ranker if free-text notes start to dominate. Hard filters still run first.
- Point `LLM_BASE_URL` at another OpenAI-compatible host without changing the service.
