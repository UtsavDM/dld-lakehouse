# ADR 0006: The gateway contract and the politeness policy

**Status:** accepted (2026-06-12)

## Context
The DLD open-data gateway is keyless but undocumented. The request shape was
reverse-engineered from dubailand.gov.ae's own page scripts and verified by
direct probing on 2026-06-11.

## The contract (as verified)
- `POST https://gateway.dubailand.gov.ae/open-data/{transactions|rents|...}`
- Headers: `Content-Type: application/json`, `Accept: application/json`,
  `consumer-id: <public value from the page's apiConfig>`, `AppUser:` (empty).
  The consumer-id can rotate → re-scraped at runtime, config value is only a
  fallback.
- Body: every `P_*` filter key present (empty string = no filter); dates in
  **MM/DD/YYYY**; `P_TAKE`/`P_SKIP` paginate (1000/page verified).
- Envelope: `{timeStamp, responseCode, validationErrorsList,
  response:{result:[...]}}`; each row carries a `TOTAL` count.
- **The gateway serves the current calendar year only** (verified by
  bisection). Consequence: this pipeline's forward archive is the history
  keeper, and recovery from downtime is impossible across a year boundary —
  data from year Y becomes unfetchable once Y+1 starts.

## Politeness policy
- ≥1.5s + jitter between requests; modest pages; sequential, never parallel.
- Exponential backoff on 5xx; **hard stop, no retry, on 429 or any non-JSON
  (captcha/WAF) response** — a captcha feature-gate exists in the site code
  and is currently unenforced; behaving well keeps it that way.
- Honest User-Agent; no header/IP games.
- Poll no faster than the source's measured refresh cadence justifies.

## Consequences
- Total load: low hundreds of small requests/day, spread out — comparable to
  a single human browsing session.
- If the contract changes (id rotation, new params), the client fails loudly
  and the fix is one config/scrape update, not an architecture change.
