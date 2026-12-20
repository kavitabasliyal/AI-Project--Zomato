# Edge cases

Corner scenarios for every phase in [implementation-plan.md](implementation-plan.md). Expected behavior follows [architecture.md](architecture.md).

A case belongs to the earliest phase that can enforce it. Later phases must keep that behavior.

## Phase 0 — Scaffold

| Case | Input | Expected |
| --- | --- | --- |
| Rating bounds | `min_rating` 0 and 5 | Accepted. |
| Rating just outside | `-0.1` and `5.1` | Rejected. |
| Notes length | 280 characters, then 281 | 280 accepted. 281 rejected. |
| Blank notes | `""` or spaces only | Stored as empty. Optional field. |
| Unicode notes | `family-friendly, café` | Accepted within the 280 limit. |
| Budget empty | omitted or null | Means any cost. |
| Cuisine empty | `[]` | Means any cuisine. |
| Bad budget token | `"cheap"` | Rejected. Allowed values are `low`, `medium`, `high`, or empty. |
| Defaults | missing `include_unrated` | False. |
| Limits | `CANDIDATE_LIMIT=15`, `TOP_K=5` | Read from the environment. |
| Inverted limits | `TOP_K` greater than `CANDIDATE_LIMIT` | Reject at startup. The shortlist cannot be smaller than the card count. |
| Zero limits | `TOP_K=0` or `CANDIDATE_LIMIT=0` | Reject at startup. |
| Bad numbers | `LLM_TIMEOUT_SECONDS=abc` | Fail when settings load, with the variable name. |
| Missing `.env` | no file, no env vars | Process starts with documented defaults. The API key may be empty until a live model call. |
| Secret file | `.env` present | Git status does not show it. `.env.example` has empty secrets. |
| Catalog output | `data/catalog/` after a build | Gitignored. |

## Phase 1 — Parsers

| Case | Input | Expected |
| --- | --- | --- |
| Normal rating | `4.1/5` | `4.1`. |
| Spaced rating | `4.1 / 5` | `4.1`. |
| Bare number | `4` | `4.0`. |
| Unrated tokens | `NEW`, `new`, `-`, blank, `nan`, `null`, `None` | Missing. |
| Out of range | `6/5`, `-1/5` | Missing. |
| Exact ends | `0/5`, `5/5` | `0.0` and `5.0`. |
| Thousands cost | `1,200` | `1200`. |
| Rupee and spaces | `₹ 800` | `800`. |
| Zero cost | `0` | `0`. A later budget filter can still exclude it. |
| Decimal cost | `800.5` | `800` after non-digits are removed, or missing if the parser only accepts integers. Pick one and test it. Do not raise. |
| Garbage cost | `abc`, blank | Missing. |
| Votes with comma | `2,556` as text | `2556`. |
| Missing votes | blank | `0`. |
| Negative votes | `-3` | `0`. |
| Cuisine spacing | `" Italian, Chinese "` | `["Italian", "Chinese"]`. |
| Empty cuisine slots | `"Italian,, Chinese,"` | `["Italian", "Chinese"]`. |
| Cuisine only commas | `",,,"` | Empty list. |
| Yes/No case | `Yes`, `yes`, `NO` | True, true, false. |
| Other flags | `Y`, `1`, `true` | Missing or false. Only `Yes` is true. |
| Mojibake name | `CafÃ©` that round-trips to `Café` | `Café`. |
| Failed repair | round trip is still garbage | Original string kept. |
| Blank name | `"   "` | Empty after strip. Phase 3 drops the row. |

## Phase 2 — Dedupe and snippets

| Case | Input | Expected |
| --- | --- | --- |
| Three listings | same name and address, different `listed_in(type)` | One restaurant. Listing types union. |
| Case and space | `Spice Elephant` and ` spice elephant ` at the same address | One group. |
| Same name, two addresses | two branches | Two restaurants. |
| Vote winner | votes 10, 800, and 50 | Base row is the one with 800 votes. |
| Vote tie | two rows with the same votes | Higher rating wins. If ratings also tie, the result is stable across runs. |
| Split facts | cost only on a low-vote row, `online_order` Yes only on another | Merged row keeps that cost and `online_order` true. |
| Conflicting flags | one row Yes, one row No | True wins. |
| Ratings | 3.2 and 4.6 | 4.6 kept. |
| Both ratings missing | both `NEW` | Rating stays missing. |
| Cuisine overlap | `Italian, Cafe` and `Cafe, Chinese` | `Italian`, `Cafe`, `Chinese` once each. |
| Dish cap | 12 dishes across the group | 8 kept. |
| Id stability | same name and address built twice | Same 16-hex id. |
| Pipe in the name | name contains `\|` | Still hashed as `lower(name)\|lower(address)`. Document the string so a pipe cannot merge two places. |
| Missing address | name set, address blank | Group key uses the empty address. Rows with the same name and no address collapse together. |
| URL query | same place, different `?context=` | One restaurant. Query string is not part of the id. |
| Phone and menu | present on the source row | Absent from the deduped record. |
| Empty reviews | `[]`, blank, `nan` | Zero snippets. No exception. |
| Malformed reviews | not a list of pairs | Zero snippets. No exception. |
| `RATED` prefix | `RATED\n Great food` | Prefix removed. |
| Short review | 40 characters | Kept whole. |
| Long review | 500 characters | Cut at 240. |
| Exactly 240 | 240 characters | Kept whole. |
| One review | a single pair | One snippet. |
| Tie on review rating | two reviews both `4.0` | Two snippets, stable order. |
| More than two | five reviews | The two highest-rated snippets. |

## Phase 3 — Catalog build

| Case | Input | Expected |
| --- | --- | --- |
| Happy build | network up, empty `data/catalog/` | Exit 0. Both files exist. Counts and three rupee cuts print. |
| Second build | catalog already present | Both files replaced. Ids for the same name and address stay the same. |
| Download fails, catalog exists | Hugging Face error | Non-zero exit. Previous Parquet and metadata stay byte-for-byte. |
| Download fails, nothing built yet | no catalog | Non-zero exit. No half-written Parquet left as the live file. |
| Crash after temp write | process killed before replace | Live catalog unchanged. Temp files may remain. |
| Parquet replaced, metadata not | failure between the two replaces | Avoid this. Replace as a pair, or replace metadata first only after both temps are valid. A reader must not see new restaurants with old budget bands. |
| Row with no name | blank name | Dropped. Counted in `rows dropped for missing name`. |
| All costs missing | no parseable cost | Build still finishes. Budget bands are recorded as unknown. The form offers Any until a later build has costs. |
| Cost on a boundary | many rows share the tertile cut | A cost equal to the low/medium cut falls in one band only. Document the edge in `metadata.json` and test it. |
| All ratings missing | every `rate` is `NEW` | `missing-rating` count equals unique restaurants. File still writes. |
| Location values | raw `location` column | Neighbourhoods such as Banashankari. `Delhi` and `Bangalore` are absent. |
| Location case variants | `Banashankari` and `banashankari` | One option in metadata, compared case-insensitively. |
| Cuisine used once | a token on a single row | Stored with count 1. The UI may hide it. The token still filters if sent to the API. |
| Huge `reviews_list` | a row near 1 MB of review text | Snippets only. The serving file is far smaller than the 574 MB source. |
| Offline rerun | no network, catalog present | Not required to refresh. The existing catalog still loads. |

## Phase 4 — Catalog store

| Case | Input | Expected |
| --- | --- | --- |
| Missing Parquet | no `restaurants.parquet` | Error names `python -m app.ingestion.build_catalog`. |
| Parquet without metadata | file deleted by hand | Error names the missing file. Do not invent empty option lists. |
| Corrupt Parquet | truncated file | Load fails with a read error. The process does not pretend the catalog is empty. |
| Known id | id from the file | That restaurant. |
| Unknown id | random 16 hex chars | Lookup returns nothing. Callers skip the id. |
| Duplicate ids | bad build wrote two rows | Load fails, or the first row wins and the duplicate is logged. Do not return two cards for one id. |
| Empty file | zero rows, valid schema | Loads. Options may be empty. Recommendations return an empty list. |
| Stale process | catalog rebuilt on disk after startup | This process keeps the copy it loaded. A new process sees the new file. |
| Id case | lookup with different hex case | Match the stored id exactly, or normalize to lowercase and test that. |

## Phase 5 — Retrieval

| Case | Input | Expected |
| --- | --- | --- |
| Locality case | `banashankari` vs `Banashankari` | Same matches. |
| Listed area | locality equals `listed_areas`, not `location` | Row kept. |
| Unknown locality | `Delhi`, `Bangalore` | No rows. The service rejects this before scoring. The filter itself returns empty. |
| No restaurants there | a real neighbourhood with zero rows in the fixture | Empty pool. Locality is not widened. |
| Cuisine any | `cuisines` empty | Cuisine does not remove rows. |
| One of many | restaurant is `Cafe, Italian`, user picks `Italian` | Kept. |
| No overlap | user picks `Thai`, row is `Italian` | Removed before relaxation. |
| Substring step | user picks `Indian`, row is `North Indian`, exact match missed | Widens to substring. Note says cuisine was widened. |
| Still short after substring | fewer than 15 | Cuisine filter dropped next. |
| Stop early | substring match already yields 15 | Later steps do not run. Their notes are absent. |
| Rating floor | rating equal to `min_rating` | Kept. |
| Just under | one tenth below | Removed. |
| Missing rating | `include_unrated` false | Removed. |
| Missing rating allowed | `include_unrated` true | Kept, and scored as rating 0. |
| Budget any | budget empty | Cost does not remove rows, including missing cost. |
| Budget set, cost missing | `low` and null cost | Removed. |
| Cost on the cut | cost equals the documented band edge | One band only, matching `metadata.json`. |
| Neighbouring band | `low` still short | Also allows `medium`. Does not allow `high` in the same step. |
| Medium still short | budget `medium` | Allows both neighbours. |
| High still short | budget `high` | Also allows `medium`. |
| Rating relax once | still short after cuisine steps | `min_rating` drops by 0.3 once. A second drop does not happen. |
| Rating already 0 | `min_rating` 0 | The 0.3 step leaves it at 0. |
| Empty after every step | nothing in that locality | Empty list. No model call from later phases. |
| Over 15 | 40 matches | Top 15 by score. |
| Exactly 15 | 15 matches | All 15, no relaxation. |
| Score tie | same rating and votes | Stable order. |
| Zero votes | `votes` 0 | `log(1 + 0)` is 0. Row can still rank on rating. |
| Soft bonus cap | note contains quick, family, and buffet | Bonus at most 0.4. |
| Bonus once | Quick Bites and Delivery and online order | Quick bonus applied once, not three times. |
| Bonus case | `QUICK service` | Matches `quick`. |
| Bonus cannot jump a gap | 4.8 with no bonus vs 3.1 with every bonus | 4.8 ranks first on a fixture where the rating gap is large. |
| Note with no keyword | `outdoor seating` | Bonus 0. The note still goes to the model in phase 6. |

## Phase 6 — LLM contract

| Case | Input | Expected |
| --- | --- | --- |
| Prompt ids | 15 candidates | Every candidate id appears in the user message. |
| Prompt privacy | row has a phone and a raw review dump | Neither appears. One snippet of at most 240 characters does. |
| Dish cap | 8 dishes on the row | At most 5 in the prompt. |
| Snippet cap | 2 stored snippets | 1 in the prompt. |
| No snippet | empty list | Prompt omits review text and does not invent one. |
| First call valid | JSON object | Returned. No retry. |
| Timeout then success | first call times out, second is valid | The second body is used. |
| HTTP 401, 429, 500 | twice | Client raises after one retry. |
| Invalid JSON then valid | `not json`, then a JSON object | The second body is used. |
| Invalid twice | prose twice | Client raises. |
| Markdown fence | `` ```json { ... } ``` `` | Accepted if the object inside parses. If it does not, it counts as invalid JSON. |
| Extra keys | `"confidence": 0.9` | Ignored. |
| Not an object | a JSON array | Invalid. |
| Empty body | `""` | Invalid. |
| Summary length | 600 characters, then 601 | 600 kept. Longer text is cut to 600 or the item is dropped. Test the chosen rule. |
| Empty summary | `""` | Treated as missing. Fallback summary is used when no usable summary remains. |
| Explanation length | 500 and 501 | 500 kept. Longer text is cut or the item is dropped. |
| Duplicate ids | same id at rank 1 and rank 3 | First one kept. |
| Unknown id | id not in the candidate set | Dropped. |
| All ids unknown | none of the returned ids match | Zero model cards. Phase 7 fills from the deterministic list. |
| Shortfall | 2 valid cards, `TOP_K` 5 | 3 padded cards from the next deterministic candidates. |
| Already enough | 8 valid cards | Cut to 5 after sorting by rank. |
| Rank ties | two items with rank 1 | Deterministic score breaks the tie. |
| Rank missing or not an int | `"rank": "1"` | Item dropped, or coerced and tested. Do not raise. |
| Negative rank | `-1` | Item dropped. |
| Explanation missing | no explanation field | Item dropped. |

## Phase 7 — Recommendation service

| Case | Input | Expected |
| --- | --- | --- |
| Unknown locality | `Delhi` | Error before any model call. |
| Unknown cuisine | `Martian` | Error before any model call. |
| Known locality, any cuisine | Banashankari, cuisines empty | Model may be called. |
| Empty pool | real locality, filters wipe it out | Empty recommendations. Summary states the filters. Model client is not called. |
| Model invents a name | explanation JSON has a different display name | Card name, cuisine, rating, and cost come from the catalog row for that id. |
| Model invents a price | explanation says ₹200, catalog says 800 | Cost label uses 800. |
| Missing rating on the row | catalog rating null | Card shows "Not rated". |
| Missing cost on the row | catalog cost null, budget was Any | Card shows "Cost not listed". |
| Partial model list | 3 known ids | 5 cards. The extra two use the template explanation and the next deterministic ids. |
| Zero known ids | model returns only unknown ids | `used_fallback` true. Template summary. Top `TOP_K` by score. |
| Client raises | timeout after the one retry | Same fallback. `used_fallback` true. |
| Success | valid ids | `used_fallback` false. |
| Stale id | id was in the shortlist but missing at hydrate | That id is skipped and the next deterministic row fills the slot. |
| Relaxation | cuisine was widened | `relaxations` lists that note. |
| Family note, no evidence | "family-friendly" and the row is Quick Bites with no book-table | The model text may say the listing does not show that. The service does not add a family claim of its own. |
| Card count | 15 candidates | At most 5 cards. |

## Phase 8 — HTTP API

| Case | Input | Expected |
| --- | --- | --- |
| Health, catalog loaded | Parquet present | 200, `catalog_loaded` true, restaurant count greater than 0. |
| Health, catalog missing | no Parquet | 200, `catalog_loaded` false, count 0. This route stays up so a caller can see why. |
| Options, catalog missing | no Parquet | 503, body includes the build command. |
| Options, catalog loaded | metadata present | 200, locations, cuisines, and budget bands. |
| Recommend, unknown locality | `"location": "Delhi"` | 422, body names `location`. |
| Recommend, unknown cuisine | `"cuisines": ["Martian"]` | 422, body names `cuisines`. |
| Recommend, bad rating | `5.1` | 422 from validation. |
| Recommend, notes too long | 281 characters | 422. |
| Recommend, empty body | `{}` | 422, location required. |
| Recommend, catalog missing | valid locality shape, no file | 503 and the build command. |
| Recommend, no matches | filters empty the pool | 200, empty `recommendations`, summary states the filters. |
| Recommend, model down | client raises | 200, `used_fallback` true, deterministic cards. Not a 500. |
| Recommend, success | catalog locality | 200, up to 5 cards. |
| Wrong method | GET `/api/recommendations` | 405. |
| Extra JSON field | `"debug": true` | Ignored, or 422 if the model forbids extras. Pick one and test it. |

## Phase 9 — Streamlit UI

| Case | Input | Expected |
| --- | --- | --- |
| Catalog missing on startup | no Parquet | Build command is visible. Submit does not call the model. |
| Locality required | submit with no locality | Form blocks submit. |
| Locality list | options from metadata | Neighbourhoods. Delhi and Bangalore are not choices. |
| Budget Any | Any selected | Sent as empty budget. |
| Budget labels | metadata cuts | Labels show the rupee ranges, including a cost that sits on the cut. |
| Cuisine empty | nothing selected | Sent as any cuisine. |
| Slider ends | 0.0 and 5.0 | Accepted. |
| Notes at the limit | 280 and 281 | 280 can be submitted. 281 cannot. |
| Family note | `family-friendly` | Reaches the service as `notes`. |
| Relaxation | cuisine widened | The note is visible above the cards. |
| Fallback | bad API key | Cards still render. The fallback summary is visible. |
| Unrated row | null rating | "Not rated", not a blank or a zero presented as a real rating. |
| No cost | null cost | "Cost not listed". |
| Fewer than five | pool has 2 rows | 2 cards, not padded with empty shells. |
| Name with accents | `Café` | Shown as stored. The link uses the catalog URL. |
| Double submit | two clicks | Second run waits or replaces the first result. Two different result lists are not mixed. |
| Rebuild while the app is open | new Parquet on disk | The open session keeps the catalog it loaded until restart or an explicit reload. |

## Phase 10 — End to end

| Case | Input | Expected |
| --- | --- | --- |
| Unit tests | `pytest` with no network | Pass. No Hugging Face download in the test run. |
| Build printout | `python -m app.ingestion.build_catalog` | Raw rows, unique restaurants, missing rating, missing cost, three rupee cuts. |
| Main UI path | Banashankari, Italian or Chinese, rating 3.5, a short note | Five cards, or fewer only with a summary that the pool was smaller. |
| Fact check | each card id | Name, cuisine, rating, and cost match that Parquet row. |
| Model down | bad `LLM_API_KEY` or API stopped | Cards still appear. `used_fallback` is true. Streamlit shows the fallback summary. |
| UI and API agree | same preferences on both | Same restaurant ids in the same order. |
| Second build | command run again | New files replace the old ones. A process started after the build sees the new counts. |
| Missing key at the live check | `.env` has no key | Fallback path works. Phase 1 through 7 tests still pass without a key. |

## Cross-phase cases

These span more than one phase. The phase that should lock the behavior is in the last column.

| Case | What goes wrong if missed | Lock in |
| --- | --- | --- |
| `Delhi` or `Bangalore` as the city | Empty or confusing results. The dataset has neighbourhoods. | Phase 3 options, phase 5 filter, phase 9 select list |
| Model returns a cheaper price than the catalog | The card lies. | Phase 7 hydrate |
| Full `reviews_list` sent to the model | Huge prompt, and private-looking review text. | Phase 2 store, phase 6 prompt |
| Phone on the card or in the prompt | Data the architecture drops. | Phase 2, phase 6 |
| Locality dropped to fill 15 rows | Recommendations leave the user's neighbourhood. | Phase 5 |
| HTTP 500 when the model is down | The user gets no list, though a catalog ranking exists. | Phase 7 and 8 |
| Tests download the dataset | Slow, flaky, and against the plan. | Phases 1, 2, 5, 6, 7 |
| Half-written catalog after a failed build | Next request reads a torn Parquet. | Phase 3 |
| `TOP_K` larger than the candidate list | Parser cannot pad from ids the model never saw, unless the service passes the full scored pool. Pass the scored pool into the parser, not only the model JSON. | Phase 6 and 7 |
