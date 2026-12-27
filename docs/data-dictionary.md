# Data dictionary — DLD source extracts

What is in `data/source_extracts/`, how it got there, field by field, with real
examples and the traps that will silently corrupt an aggregate if you miss them.

Scope: the **landing layer only** — files exactly as the downloader wrote them.
Nothing here is parsed, typed or de-duplicated; that is the integrated layer's
job. Field inventories and fill rates were measured directly from the archive
(sample sizes stated per section), not read off any DLD documentation — the API
is undocumented.

**Read in order.** §1–§4 explain where the files come from and how one line is
shaped; §5–§6 are the field reference; §7–§8 are the rules you must apply before
publishing any number.

---

## 1. Where the data comes from

Dubai Land Department (DLD) registers every property transaction in Dubai.
Two distinct registration streams are archived here:

| dataset | what one row is | covers |
|---|---|---|
| `rents` | one tenancy contract registered through **Ejari** | every legal lease in Dubai (registration is mandatory) |
| `transactions` | one sale, mortgage or gift registered with DLD | all registered property transfers and charges |

Both are public open data, served by the gateway behind DLD's own open-data
webpage (`gateway.dubailand.gov.ae/open-data`). The API is undocumented and was
reverse-engineered from that page — see `docs/adr/0006-polite-client-contract.md`.

**Why this archive exists:** the gateway only ever serves the *current calendar
year*. On 1 January the previous year disappears from it, and the official
historical archive (Dubai Pulse) went offline mid-migration. Days not downloaded
before the year rolls over are unrecoverable.

---

## 2. How the download job works

One command does everything:

```bash
dld-download                  # download whatever is missing
dld-download --dry-run        # print what it would do, touch nothing
dld-download --max-slots 50   # stop after 50 days; next run resumes
dld-download --dataset rents  # one dataset instead of both
```

Source: `src/source_extracts/`, entry point `download.py:main()`.

### 2.1 The vocabulary

| term | meaning |
|---|---|
| **slot** | **one Dubai-local calendar day.** The unit of downloading, of file naming, and of the bookmark. "356 slots" = 356 days. Defined in `slots.py`. |
| **watermark** | the bookmark: *"every day up to and including this date has been downloaded at least once."* One per dataset, stored in `data/control/watermarks.json`. |
| **`fetch_ts`** | the UTC timestamp of **when you downloaded**, e.g. `20261222T201232Z` → 2026-12-22 20:12:32 UTC. Stamped into the filename and into every line. |
| **catch-up** | the job phase that downloads days never downloaded before. |
| **lookback** | the job phase that **re-downloads recent days** to pick up late registrations. |
| **page** | one API response. Big days need several; `page_size` is 10,000 rows. |
| **`TOTAL`** | the row count the gateway itself reports. Used to know when paging is done, and kept as an integrity check. |

### 2.2 What one run actually does

For each dataset, in order:

**Step 1 — work out what is missing** (`slots.py:pending_slots`)

```python
start = watermark + 1 day        # resume the day after the bookmark
yesterday = today - 1 day        # today is NEVER downloaded
return [start .. yesterday]
```

Today is deliberately excluded: it is still accumulating registrations, so
downloading it would capture a half-finished day and then mark it complete.
Tomorrow's run picks it up whole.

If the watermark is from a *previous year*, the function logs a loud warning and
restarts from 1 January — because the gap through 31 December can no longer be
fetched from this API at all. That warning is the one error in this system you
can never repair.

**Step 2 — download each missing day** (`download.py:download_one_day`)

```python
for page in client.fetch_slot(...):   # one day may be several pages
    pages.append(page.rows)           # held in MEMORY, not written yet
path = writer.write_slot_fetch(...)   # one file, written once, at the end
store.log_run(...)                    # append a line to runs.jsonl
store.advance(dataset, slot)          # ONLY NOW move the bookmark
```

That ordering is the whole reliability story. All pages are held in memory until
the day is complete, so a crash mid-download leaves **nothing** on disk — a day
is either fully present or absent, never partial. The bookmark advances only
after the file lands, so it can never point at a day that isn't really there.

`ExtractWriter` writes to a `.gz.tmp` name and then `os.replace()`s it into
place — an atomic rename, so no reader ever sees a half-written file. The
watermark is written the same way. It also **refuses to overwrite**: if a file
with that `fetch_ts` already exists, it raises rather than clobbering it
(ADR 0003).

**Step 3 — re-check recent days** (the lookback)

Runs **only if the catch-up fully finished** (`caught_up = len(todo) == len(pending)`).
If you used `--max-slots`, or the run died early, the lookback is skipped
entirely — there is no point re-checking recent days while older ones are still
missing.

### 2.3 Why there are 6 extra files — the lookback explained

After the final run, `transactions` had **362 files across 356 day-folders**.
Six day-folders contain two files each:

```
slot_date=2026-12-16 -> fetch_ts=20261222T193207Z   (catch-up,  674 rows)
                        fetch_ts=20261222T201232Z   (lookback,  674 rows)
...through 2026-12-21
```

Why: registrations can enter the gateway *days after* the transaction happened.
A day downloaded on Tuesday may have grown by Friday. So once caught up, the job
re-downloads the last `lookback_days` days (config: 7) to collect the stragglers.

Because files are immutable, a re-download does not replace the old file — it
lands **beside** it with a new `fetch_ts`. Both versions are kept, which is what
makes the archive a record of *what DLD was saying at each point in time*, not
just what it says now.

**Why `rents` got zero extra files despite the same setting.** The code skips a
lookback day it already fetched this run:

```python
for slot in relook:
    if slot in downloaded:
        continue        # already downloaded moments ago
```

The `rents` catch-up ran all the way to 2026-12-22, so all 7 lookback days had
*just* been downloaded and were skipped. `transactions` only needed one new day
(2026-12-22), so its other 6 lookback days were genuinely re-fetched. Same
config, different outcome, entirely explained by how far behind each dataset was.

**Reading the duplicates downstream:** `fetch_ts` is the column that orders
them, which is why it exists as data and not merely as a filename. But do **not**
apply a naive "latest fetch of the day wins" — that silently destroys records.
See §8.9: the gateway withdraws rows as well as adding them.

### 2.4 Why `lookback_days` should be raised from 7 to ~90

Current setting: `lookback_days: 7`.

For `rents`, a slot is keyed on the contract's **`START_DATE`**, but a contract
is often registered well *after* it starts (§7). Measured lag on one day's file:

| min | p25 | median | p90 | max |
|---|---|---|---|---|
| −20 d | −1 d | 0 d | **+26 d** | **+145 d** |

39% of contracts were registered *after* their start date. A 7-day re-check
therefore closes only a sliver of the window: contracts for a given day keep
arriving for **months**, long after the lookback has stopped looking.

Consequence: a nightly job left at 7 will **permanently under-count every recent
month**, and the shortfall shrinks as months age — producing a chart that slopes
downward at the right-hand edge purely as an artefact. That is the most
misleading failure mode a market dashboard can have.

The existing archive is unaffected: it was backfilled months in arrears, so the
registrations had already landed.

**Observed directly.** The 2026-12-24 run re-fetched the previous week. Comparing
each day's first fetch against its second, 24 hours apart:

| slot | first fetch | 24 h later | delta |
|---|---|---|---|
| rents 2026-12-17 | 1,215 | 1,246 | **+31** |
| rents 2026-12-18 | 1,333 | 1,364 | **+31** |
| rents 2026-12-19 | 938 | 964 | **+26** |
| rents 2026-12-20 | 2,658 | 2,851 | **+193** |
| rents 2026-12-21 | 1,325 | 1,421 | **+96** |
| rents 2026-12-22 | 1,113 | 1,232 | **+119** |
| **all 7 transactions days** | — | — | **0** |

**Every rents day grew; no transactions day did.** 496 contracts arrived in a
single day for days already downloaded — 2026-12-20 gained 7.3% of itself. This
is the lag in §7 happening in real time, and it confirms the split in behaviour:
`transactions` are effectively final once registered, while `rents` keep
accruing for months against a slot keyed on contract start. The lookback matters
for `rents` and barely at all for `transactions` — so if the nightly cost of a
90-day window is a concern, widen it for `rents` only.

**The cost of fixing it naively:** 90 days re-downloaded nightly is ~90 × 22 s
≈ 33 minutes for `rents` alone. The cheaper shape is tiered — keep a short
nightly lookback for freshness, and run a wider sweep weekly:

```yaml
lookback_days: 7          # nightly, cheap
# plus a weekly re-sweep of the last 90 days
```

Either way, the current configuration is a known defect, not a design choice.

### 2.5 Politeness and the throttle stop

The client (`api_client.py`) is built to be a good citizen of a public service:

| rule | setting |
|---|---|
| minimum gap between requests | `min_delay_s: 1.5` plus `jitter_s: 1.0` random |
| retries on **server** errors (5xx) or dropped connections | 4 attempts, backoff 5 s → 10 s → 20 s → 40 s |
| on **HTTP 429** (rate limited) | **hard stop, never retried** — raises `ThrottleSignal` |
| on an HTML response instead of JSON (captcha/WAF page) | **hard stop** — same signal |

A throttle stop exits with **code 2** and logs a `status: "throttled"` line. The
watermark is left intact, so a later run resumes exactly where it halted.
Exit code 0 means success; code 2 means "the gateway asked us to back off".

Page size is 10,000 because the gateway charges roughly 20 s of fixed server
time *per request* regardless of size — so one large page is dramatically
cheaper for DLD than ten small ones.

The `consumer-id` header is scraped live from DLD's own public page each run,
falling back to the value in config if the scrape fails. It is a public value
embedded in that page, not a credential.

### 2.6 The two control files

**`data/control/watermarks.json`** — the bookmark:

```json
{
  "transactions": {"last_complete_slot": "2026-12-22", "updated_at": "2026-12-22T20:12:29+00:00"},
  "rents":        {"last_complete_slot": "2026-12-22", "updated_at": "2026-12-22T21:46:37+00:00"}
}
```

It **never moves backwards** (`watermarks.py:advance` returns early if the new
slot is older). Fastest way to see how current the archive is.

**`data/control/runs.jsonl`** — one line per day downloaded:

```json
{"job": "catch-up", "dataset": "rents", "slot": "2026-01-01",
 "rows": 32609, "reported_total": 32609, "pages": 4,
 "file": "data\\source_extracts\\rents\\slot_date=2026-01-01\\fetch_ts=...",
 "seconds": 119.3, "status": "ok", "logged_at": "2026-06-15T08:47:18+00:00"}
```

| field | meaning |
|---|---|
| `job` | `backfill`, `catch-up` or `lookback` — which phase fetched it |
| `rows` vs `reported_total` | **the integrity check.** Equal means you retrieved exactly what the gateway said existed. `reported_total` is `null` on empty days (no rows, so no `TOTAL` to report). |
| `pages` | how many API calls that day needed |
| `seconds` | wall time, useful for spotting a degrading gateway |
| `status` | `ok`, or `throttled` on a politeness stop |

> **`runs.jsonl` is a history of attempts, not an inventory of files.** It
> contains lines from superseded runs whose files no longer exist. Example:
> `rents` slots 1–26 January each have *two* `catch-up` lines — one at
> `08:03Z` with `rows: 0`, one at `09:00Z` with real data. The first batch ran
> before `P_DATE_TYPE` was discovered to be mandatory (an empty value returns
> zero rows for every date); those empty files were deleted and the days
> re-fetched. Early lines also reference a `data\landing\` path from before the
> folder was renamed to `source_extracts`.
>
> **To inventory what you actually have, read the filesystem, not this log.**

---

## 3. File layout

One file per download of one day, per dataset:

```
data/source_extracts/rents/slot_date=2026-01-21/fetch_ts=20260615T090040Z.jsonl.gz
                     |      |                    |
                  dataset   the day the          when it was
                            records belong to    downloaded
```

Two different dates, and the distinction is load-bearing:

- **`slot_date`** — the data's own date (§2.1 "slot").
- **`fetch_ts`** — when you downloaded it. Multiple per day-folder is normal
  and expected (§2.3).

`.jsonl.gz` is gzipped JSON Lines: one complete JSON object per line, no
wrapping array — streamable line-by-line and trivially appendable.

An empty day still lands a **zero-line file** (64 bytes gzipped). That is
deliberate: "0 transactions that day" is a fact, and the file is the proof the
day was actually downloaded rather than skipped. See §7 for which days are
structurally empty.

---

## 4. Line structure

Every line: four envelope fields added by the downloader, plus the untouched
API response under `record`.

```json
{"dataset": "rents", "slot_date": "2026-01-21", "fetch_ts": "20260615T090040Z",
 "page": 0, "record": { ... }}
```

| envelope field | purpose |
|---|---|
| `dataset` | makes a line self-describing if moved out of its folder |
| `slot_date` | the day these records belong to |
| `fetch_ts` | **duplicate resolution key — latest fetch wins** (§2.3) |
| `page` | which API page it came from (0 for most days; busy days reach 4) |

`record` is stored byte-for-byte as received: no renaming, no type conversion,
nothing dropped. A source schema change can therefore never break the load.

Two fields inside `record` are API bookkeeping, not data:

| field | meaning |
|---|---|
| `TOTAL` | how many rows the gateway says match the query, repeated on every row |
| `RN` | row number within the result set |

---

## 5. `rents` — fields

Fill rates measured over **176,646 contracts** (59 day-files, 2026-01-01 →
2026-02-28).

### Always populated

| field | type | notes |
|---|---|---|
| `AREA_EN` / `AREA_AR` | string | DLD **administrative sector** name, e.g. `Al Karama`, `Warsan Fourth`. Title case. **Does not share a vocabulary with the transactions `AREA_EN`** — see §8.6. |
| `ANNUAL_AMOUNT` | number | rent normalised to one year, AED. **Use this.** |
| `CONTRACT_AMOUNT` | number | total over the whole term. Differs from `ANNUAL_AMOUNT` in **15.4%** of rows. |
| `ACTUAL_AREA` | number | floor area in **square metres**. Multiply by 10.7639 for sq ft. |
| `VERSION_EN` | enum | `New` (43.5%) or `Renewed` (56.5%) — new tenant vs sitting tenant. The most commercially valuable field in the dataset. |
| `START_DATE` / `END_DATE` | timestamp | contract term. **`START_DATE` is what the slot is keyed on** (§7). |
| `REGISTRATION_DATE` | timestamp | when it was filed with Ejari. Can precede or follow `START_DATE` (§7). |
| `PROP_TYPE_EN` | enum | `Unit`, `Villa`, `Land`, `Building` |
| `PROP_SUB_TYPE_EN` | enum | `Flat`, `Villa`, `Office`, `Shop`, ... |
| `USAGE_EN` | enum | `Residential` or `Commercial`. **Filter this first** — offices and warehouses share the feed. |
| `IS_FREE_HOLD_EN` | enum | `Free Hold` / `Non Free Hold`. Affects who may *own*, not who may rent. |

### Sparsely populated — do not build on these

| field | fill rate |
|---|---|
| `PROJECT_EN` | 25.9% |
| `ROOMS` | **3.1%** — populated for villas, essentially never for flats |
| `PARKING` | 1.9% |
| `MASTER_PROJECT_EN` | 0.03% |
| `NEAREST_METRO_EN` / `NEAREST_MALL_EN` / `NEAREST_LANDMARK_EN` | partial; useful only as a coarse location proxy |

### Always empty — there is no unit or building key

`PROPERTY_ID` (always `0`), `PARCEL_ID`, `CONTRACT_NUMBER`, `VERSION_NUMBER`,
`AREA_ID`, `LAND_PROPERTY_ID`, `EJARI_PROPERTY_TYPE_ID`.

**Consequence: per-building and per-bedroom rent analysis is not possible from
this feed.** The finest honest grain is
`area × property sub-type × size band × new/renewed`.

### Worked examples

A renewal — 169 m² flat in Mankhool, AED 90,000/yr (~AED 49/sqft):

```
VERSION_EN 'Renewed'   AREA_EN 'Mankhool'   PROP_SUB_TYPE_EN 'Flat'
ANNUAL_AMOUNT 90000    ACTUAL_AREA 169.6    IS_FREE_HOLD_EN 'Non Free Hold'
START_DATE '2026-01-21T00:00:00'   REGISTRATION_DATE '2026-02-20T10:07:26'
```

A new let — 49 m² studio in Al Barsha South Fourth, AED 55,000/yr (~AED 103/sqft):

```
VERSION_EN 'New'      AREA_EN 'Al Barsha South Fourth'   ANNUAL_AMOUNT 55000
ACTUAL_AREA 49.66     START_DATE '2026-01-21T00:00:00'
REGISTRATION_DATE '2026-01-02T13:08:31'    <- registered 19 days BEFORE start
```

Those two lines are the core market insight: AED 49/sqft for a sitting tenant
against AED 103/sqft for a newcomer, in the same week.

A villa — the only place `ROOMS` appears:

```
PROP_SUB_TYPE_EN 'Villa'   AREA_EN 'Madinat Hind 4'   ROOMS 3
PROJECT_EN 'DAMAC HILLS (2) - CENTAURY '   <- note the trailing space
ANNUAL_AMOUNT 115000   ACTUAL_AREA 174.82   NEAREST_METRO_EN None
```

Commercial stock in the same feed — exclude unless you mean to include it:

```
PROP_SUB_TYPE_EN 'Office'   USAGE_EN 'Commercial'   ANNUAL_AMOUNT 168578
```

---

## 6. `transactions` — fields

Fill rates measured over **102,088 records** (165 day-files, 2026-01-01 →
2026-06-14). Materially richer than `rents`.

### Always populated

| field | notes |
|---|---|
| `TRANSACTION_NUMBER` | `procedure-serial-year`, e.g. `102-14647-2026` |
| `INSTANCE_DATE` | when the transaction was registered. **Aggregate on this, not `slot_date`** (§7). |
| `GROUP_EN` | `Sales`, `Mortgage`, `Gifts`. **The single most important filter** (§8.1). |
| `PROCEDURE_EN` | the specific procedure: `Sell - Pre registration` (51%), `Sale` (17%), `Mortgage Registration` (13%), `Delayed Sell`, `Grant`, ... |
| `IS_OFFPLAN_EN` | `Off-Plan` or `Ready`. Over half of all records are off-plan. |
| `IS_FREE_HOLD_EN` | `Free Hold` / `Non Free Hold` |
| `USAGE_EN` | `Residential` / `Commercial` |
| `AREA_EN` | **community** name in UPPER CASE, e.g. `JUMEIRAH VILLAGE CIRCLE`, `BUSINESS BAY` |
| `TRANS_VALUE` | transaction value in AED |
| `ACTUAL_AREA` / `PROCEDURE_AREA` | area in square metres |
| `PROP_TYPE_EN` | `Unit` (apartment), `Building` (whole villa/tower), `Land` (plot). **Never average across these.** |

### Mostly populated

| field | fill rate |
|---|---|
| `PROP_SB_TYPE_EN` | 98.6% — `Flat` (75k), `Villa` (9.5k), `Office`, `Commercial` |
| `ROOMS_EN` | **88.4%** — `Studio`, `1 B/R`, `2 B/R`, `3 B/R`, ... (also `NA`) |
| `PROJECT_EN` | **86.9%** — 2,844 distinct projects |
| `PARKING` | 77.3% — free text: bay numbers (`B-14`) or counts (`1`) |
| `PARCEL_ID` | 34.1% — when present, identifies the physical plot |
| `IS_OFFPLAN` (numeric) | 53.2% — use `IS_OFFPLAN_EN` instead |

### Always empty

`PROPERTY_ID`, `PROCEDURE_ID`, `AREA_ID`, `PROPERTY_TYPE_ID`,
`PROPERTY_SUB_TYPE_ID`, `BUILDING_AGE`, `TOTAL_BUYER`, `TOTAL_SELLER`.
`MASTER_PROJECT_EN` is 0.4% — effectively empty.

### Worked examples

Off-plan purchase — 1-bed, Dubai South, AED 1,435/sqft:

```
TRANSACTION_NUMBER '102-14647-2026'   PROCEDURE_EN 'Sell - Pre registration'
IS_OFFPLAN_EN 'Off-Plan'   AREA_EN 'DUBAI SOUTH'   PROJECT_EN 'The Harmony'
ROOMS_EN '1 B/R'   TRANS_VALUE 903762.09   ACTUAL_AREA 58.49   PARCEL_ID 5992268
```

A whole villa, not a unit — note `PROP_TYPE_EN`:

```
PROP_TYPE_EN 'Building'   PROP_SB_TYPE_EN 'Villa'   ROOMS_EN '3 B/R'
AREA_EN 'MIRA'   TRANS_VALUE 2800000   ACTUAL_AREA 219.97
```

---

## 7. Date semantics and calendar artefacts

**`rents` slots are keyed on `START_DATE`, not registration date.**
`config/source_extracts.yaml` describes `P_DATE_TYPE: "1"` as "the
registration-date view". Measured on `slot_date=2026-01-21` (2,066 rows):

| | share matching the slot date |
|---|---|
| `START_DATE` | **100%** (2066 / 2066) |
| `REGISTRATION_DATE` | 33% (685 / 2066) |

The config comment is wrong; the behaviour itself is correct and useful. Treat
`P_DATE_TYPE: "1"` as the *contract-start-date view*. (The setting is still
mandatory — an empty value returns zero rows for every date, which is how the
superseded January run in §2.6 produced empty files.)

**Registration lag is long and one-sided** — the table in §2.4. 39% of contracts
are registered after their contract start; p90 is +26 days, max +145. This is
what makes `lookback_days: 7` a defect.

**`transactions` slots do not align exactly with `INSTANCE_DATE`.** In
`slot_date=2026-02-10`: 944 rows stamped 2026-02-10 and 267 stamped 2026-02-09
(likely a timezone or business-day cutoff). Always aggregate on `INSTANCE_DATE`.

### Structurally empty days

`transactions` zero-row days across the full 2026 archive, by weekday:

| Sat | Sun | Thu | all other days |
|---|---|---|---|
| **51** | **51** | 1 | 0 |

Every Saturday and Sunday is empty — the UAE weekend; DLD registers nothing.
The single empty Thursday is **2026-01-01**, New Year's Day. So roughly **102
structurally empty days a year** in transactions. Two consequences:

- A zero-row recent day is **not** evidence of a broken download. Check the
  weekday first.
- Any "transactions per day" series must handle weekends, or it will show a
  sawtooth that is purely administrative.

`rents` has no weekend pattern at all, because its slot is the contract's
*start* date and leases can be written to start any day.

**1 January is an artefact, not a trading day — in opposite directions for the
two datasets.** `rents` carries **32,609** contracts on 1 Jan against a
~2,000/day norm, because leases are overwhelmingly written to start on 1
January. `transactions` carries **zero**, because the registry is shut for the
holiday. Any daily series needs both handled explicitly.

---

## 8. Traps that silently corrupt aggregates

**8.1 Sales and mortgages double-count the same property.** Two consecutive
records, 8 seconds apart, same `PARCEL_ID` 5110000, same 70.64 m², same parking
bay `B-14`:

```
PROCEDURE_EN 'Sale'                   TRANS_VALUE 714738
PROCEDURE_EN 'Mortgage Registration'  TRANS_VALUE 568000
```

One property: bought for AED 714,738, mortgaged for AED 568,000 in the same
appointment. Measured on a single day's file:

```
naive sum of TRANS_VALUE   : AED 3,616,037,967
sum where GROUP_EN='Sales' : AED 3,179,356,052   <- correct
```

**AED 437 M of phantom volume in one day — a 14% overstatement.** Always filter
`GROUP_EN = 'Sales'` before summing value. On that day, 71 of 167 parcels
appeared more than once.

**8.2 Use `ANNUAL_AMOUNT`, never `CONTRACT_AMOUNT`.** They differ in 15.4% of
rent rows; multi-year leases otherwise read as multiplied rents.

**8.3 Filter `USAGE_EN = 'Residential'`.** Offices, shops and warehouses share
both feeds.

**8.4 Split by `PROP_TYPE_EN`.** A land plot, an apartment and a whole tower in
one "average price" is meaningless.

**8.5 `ACTUAL_AREA` is unreliable on a minority of rent rows.** Some areas
produce impossible rates (one sector shows a median renewal of AED 659/sqft,
roughly 8× its own new-let median) — likely plot-vs-unit area confusion, or one
contract covering multiple units. Winsorise and apply a per-area sanity gate
before publishing anything.

**8.6 The two datasets do not share an area vocabulary.** `transactions` uses
upper-case community names (`JUMEIRAH VILLAGE CIRCLE`, `BUSINESS BAY`); `rents`
uses title-case administrative sectors (`Al Nahda Second`, `Warsan Fourth`). A
naive join on `AREA_EN` returns **zero rows**. Any rent-vs-price (yield)
analysis requires a hand-built crosswalk first.

**8.7 Source strings are not clean.** Trailing spaces
(`'DAMAC HILLS (2) - CENTAURY '`), inconsistent casing, and typos in reference
values (`'Buj Khalifa Dubai Mall Metro Station'`). Trim and normalise in the
integrated layer.

**8.8 De-duplicate by `fetch_ts` before counting anything.** Day-folders with
multiple fetches (§2.3) will otherwise double-count every row in them.

**8.9 The source is mutable: records are withdrawn, not only added.** This is
the most consequential property in this document, and it was found by accident.

Two fetches of `transactions/slot_date=2026-12-24`, **59 minutes apart**:

| | 13:13 UTC | 14:12 UTC |
|---|---|---|
| rows | 953 | 939 |
| gateway's own `TOTAL` | 953 | 939 |
| distinct `TRANSACTION_NUMBER` | 949 | 935 |

Diffed by `TRANSACTION_NUMBER`: **17 records vanished, 3 appeared.** The
gateway's own count agrees, so this is the source changing its mind, not a
truncated download. The disappearances are a coherent batch rather than noise:

```
Lease Finance Registration  11   <- all NAD AL SHEBA GARDENS, consecutive serials
Grant                        2       810-810-2026, 810-814-2026, 810-818-2026 ...
Delayed Sell                 1
Sale                         1
Delayed Mortgage             1
Grant Pre-Registration       1
```

That pattern — one project, one procedure, sequential numbers — reads as a bulk
registration being reversed or re-keyed by the registry.

**Two hard consequences:**

1. **"Latest fetch wins" per day destroys data.** Applied to 24 December it
   would drop 17 records that demonstrably existed an hour earlier. Whether
   they *should* count is a judgement about what a withdrawal means — but it
   must be a decision in the integrated layer, not a silent side effect of a
   de-duplication rule. The recommended shape is a union across fetches keyed
   per record, marking rows absent from the newest fetch as withdrawn rather
   than deleting them. The immutable-extracts design (ADR 0003) is what makes
   this recoverable at all.

2. **`TRANSACTION_NUMBER` is not unique within a single fetch** — 953 rows but
   949 distinct values. It cannot serve alone as the record key; pair it with
   the rest of the row, or hash the record.

A third, quieter consequence: any figure you publish is a snapshot, not a fact.
Two people running the same query a day apart will get different totals, and
both will be right.

---

## 9. Measurement provenance

Every number in this document was computed from the archive on disk:

| claim | basis |
|---|---|
| rents fill rates, `VERSION_EN` split | 176,646 records, 59 files, 2026-01-01 → 2026-02-28 |
| transactions fill rates, procedure mix | 102,088 records, 165 files, 2026-01-01 → 2026-06-14 |
| date keying, registration lag, 15.4% amount split | all 2,066 rows of `rents/slot_date=2026-01-21` |
| double-count, area-name mismatch | all 1,211 rows of `transactions/slot_date=2026-02-10` |
| weekend/holiday empty days, superseded run lines | all 744 lines of `runs.jsonl` + filesystem inventory, 2026-12-23 |
| 24 h registration growth (§2.4) | first vs second fetch of 7 day-slots, 2026-12-24 |
| record withdrawal (§8.9) | two fetches of `transactions/slot_date=2026-12-24`, 59 minutes apart, diffed by `TRANSACTION_NUMBER` |

Archive state at 2026-12-27: **360 day-folders per dataset, 1 Jan → 26 Dec
2026, no gaps**; ~70 MB, mirrored to the private repo `dld-lakehouse-data`.
Re-measure after any backfill extends coverage — fill rates are not guaranteed
stable across months, and per §8.9 the row counts themselves are not stable even
within a day.
