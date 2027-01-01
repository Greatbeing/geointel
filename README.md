<p align="center">
  <a href="https://greatbeing.github.io/geointel/en/index.html"><picture><source media="(prefers-color-scheme: dark)" srcset=".github/assets/banner-dark.png"><img src=".github/assets/banner-light.png" alt="geointel — a verifiable macro forecasting and calibration intelligence system" width="100%"></picture></a>
</p>

<p align="center"><b>English</b> · <a href="README.zh-CN.md">简体中文</a></p>

<p align="center">
  <b>English edition</b>&nbsp;
  <a href="https://greatbeing.github.io/geointel/en/index.html">Home</a>
  &nbsp;·&nbsp;
  <a href="https://greatbeing.github.io/geointel/en/macro.html">10+3 Macro</a>
  &nbsp;·&nbsp;
  <a href="https://greatbeing.github.io/geointel/en/track-record.html">Track record</a>
  &nbsp;·&nbsp;
  <a href="https://greatbeing.github.io/geointel/en/methodology.html">Methodology</a>
</p>

<p align="center">
  <a href="https://github.com/Greatbeing/geointel/actions/workflows/test.yml"><img src="https://img.shields.io/github/actions/workflow/status/Greatbeing/geointel/test.yml?style=flat-square&label=tests&color=1d1d1b&labelColor=f6f3ec" alt="tests"></a>
  <img src="https://img.shields.io/badge/dependencies-none-1d1d1b?style=flat-square&labelColor=f6f3ec" alt="no dependencies">
  <img src="https://img.shields.io/badge/stdlib-python%20%2B%20sqlite-1d1d1b?style=flat-square&labelColor=f6f3ec" alt="stdlib">
</p>

<br>

# geointel

> **A verifiable macro forecasting and calibration intelligence system.** It writes judgements down before the fact, settles them by machine when they come due, and feeds the score back into the next judgement.
>
> 可验证的宏观预测校准智能系统：事前写下判断，到期由机器结算，再把分数回流进下一次判断。

Most intelligence tools stop at what happened. geointel closes the loop: it reads the world through explicit frameworks, writes the reasoning down, attaches probabilities, and settles the bill on the date it promised.

<br>

<picture><source media="(prefers-color-scheme: dark)" srcset=".github/assets/loop-dark.png"><img src=".github/assets/loop-light.png" alt="Gather → Estimate → Outcome → Intelligence → Normalize → Track → Error → Ledger"></picture>

<br>

> Updates are available via [Atom feed](https://greatbeing.github.io/geointel/feed.xml) (the latest 60 briefs and memos); the site's [sitemap](https://greatbeing.github.io/geointel/sitemap.xml) lists every page.

## The loop

Six links, each with a written artifact and a defined hand-off to the next:

| # | Link | What happens | Where it lives |
|---|---|---|---|
| 1 | **Daily digest** — perception | Every day the system collects the past 24 hours of open-source material, selects up to 70 items, and writes a five-section brief plus a market dashboard strip. | `out/digest/`, home page |
| 2 | **Signal ledger** — memory | Signals from the brief are extracted into a structured, cross-day ledger: repeated mentions continue a row, resolved themes close with a reason, unseen rows go dormant. | `out/signals/ledger.json`, `signals.html` |
| 3 | **Question promotion** — commitment | Signals that persist long enough are promoted into 90-day decision questions under per-pillar quotas; every question keeps its lineage. | `questions.json` |
| 4 | **Decision memo** — forecast | One question a day becomes a memo with scenario probabilities, triggers, falsifiers and 3–5 binary sub-forecasts bound to market series. | `out/decisions/` |
| 5 | **Machine settlement** | Due sub-forecasts and signal watch rules are settled from market data by fixed series, operator, threshold and date — no human reading the news. | `forecasts.jsonl`, ledger `score` |
| 6 | **Calibration** | Brier scores, hit rates and the signal scorecard are published, and settled calibration is fed back into the next memo's prompt. | `calibration.html`, `track-record.html` |

## What "verifiable" means

Five hard standards, enforced in code:

1. **Registered in advance, not silently rewritten.** A recorded scenario outcome is not overwritten by default: `score.py` / `review.py` refuse silent re-judgement, and changing a call requires `--force`, which appends the old outcome to `outcome_history`. Registrations made before the review date are flagged `early` and kept out of formal calibration statistics. Settled sub-forecasts are never recomputed; if a memo is regenerated with a different probability or resolution condition, its fingerprint changes and the old settlement is voided rather than reused.
2. **No look-ahead.** A memo uses only evidence available before publication. Event-trigger settlement windows are floored at the report date (`macro_events.window_items(not_before=...)`), so an event that happened before the forecast was published cannot be counted as a hit.
3. **Machine settlement.** Every sub-forecast pins its series, operator, threshold and date before the fact — e.g. `{"series": "DGS10", "op": ">=", "value": 4.5, "date": "2027-01-15"}` — and `forecast.py --settle` resolves it against the latest observation on or before the settlement date. Signal `watch_rule`s settle the same way. If the data is not there, the result is "unresolvable", not a guess.
4. **Publicly checkable.** The [track record](https://greatbeing.github.io/geointel/track-record.html), [calibration](https://greatbeing.github.io/geointel/calibration.html) and [signal ledger](https://greatbeing.github.io/geointel/signals.html) pages are rendered from the same ledgers the code writes; every judgement links back to its sources.
5. **Quantified calibration.** Scenario probabilities are scored with Brier (plus a Brier Skill Score against a uniform guess); sub-forecasts are scored with Brier and bucketed by stated probability; signal watch rules report hit / miss / unresolved and a hit rate. Once at least five sub-forecasts have settled, the calibration gap is written into the next memo's prompt.

## Five principles

**Only what is in the material.** Every conclusion carries a link to the original and its fetch time; when the material is thin, the brief says "insufficient material" rather than letting the model fill the gap.

**Framework first, judgement second.** Each pillar has a framework card (`frameworks/pillars.json`): theory, key variables, transmission mechanism, leading indicators. A memo runs the framework diagnosis first, then asks what the market has priced and where we disagree, and only then makes the call — the insight is that disagreement.

**Probabilities, not adjectives.** "May" or "could" is not a call. A memo states scenario probabilities (derived from the ranges of key variables), trigger conditions, falsifiers and a review date; it also carries 3–5 sub-forecasts bound to market series (7 / 30 / 90 days).

**Settle when due.** Sub-forecasts are settled automatically by the system from market data and scored with Brier; the error flows back into the next memo's prompt. Scenario outcomes are recorded on the review date. Right or wrong, both stay on the track-record page.

**Alerts with a high bar.** Subject, action and object must all appear in the same item; an LLM can re-check each hit item by item, and when it fails the alert degrades rather than going silent.

## Eight pillars

`questions.json` holds 15 questions today — 10 handwritten seeds and 5 LLM-replenished — each tagged with one pillar, with one question rotated per day. Every memo follows the same structure: **framework diagnosis → market pricing and disagreement → transmission chain → key uncertainties → scenarios (probabilities derived from variable ranges) → options and triggers → falsifiers**, and is scored on save for structure and analysis quality (the latter grades the reasoning: framework, disagreement, evidence for the transmission chain, drivers, probability derivation, change from the previous memo).

| Pillar | Framework focus | Key series |
|---|---|---|
| Monetary policy | Taylor-rule deviations, central-bank reaction functions, market-implied path | `DFF` `ECBDFR` `DGS2` |
| Rates & the curve | Term-premium decomposition, curve shape and the cycle | `DGS10` `US210` `TP10` (background) `DFII10` |
| Dollar & FX | Real rate differentials, dollar smile, balance of payments | `DTWEXBGS` `USDCNY` `EURUSD` `USDJPY` |
| Growth & inflation | Output gap, Phillips curve, whether inflation expectations are anchored | `CPILFESL` `PCEPILFE` `UNRATE` `T10YIE` |
| Commodities & energy | Supply-demand balance, inventories and term structure, geopolitical risk premium | `BRENT` `WTI` `HHGAS` `COPPER` (background) |
| Credit & financial conditions | Credit cycle, financial conditions indices, financial accelerator | `USHY` `VIX` |
| Fiscal & sovereign | Sovereign debt sustainability: debt dynamics Δd≈(r−g)·d−pb, IMF LIC DSF, MAC SRDSF, external vulnerability | `DFII10` `DGS10` `DTWEXBGS` + World Bank annual indicators |
| Trade & geopolitics | Tariff pass-through and trade diversion, supply-chain reconfiguration | `USDCNY` `BRENT` |

China is a core economy (alongside the US, euro area and Japan) and also a member of the regional lens below. The fiscal & sovereign pillar is about sovereign debt sustainability, not the mechanics of financing.

**Sub-forecasts (settled automatically).** Each memo's `forecasts` are binary propositions bound to daily series (for example, "US 10-year Treasury ≥ 4.50% around 2027-01-12, probability 35%"). After `market_collect.py` fetches daily data, `forecast.py` settles each proposition against the latest observation on or before its settlement date and appends the result to `forecasts.jsonl`; the track-record page shows the ledger, calibration by probability bucket, and the reading closest to the threshold. Monthly and weekly series are background only and are never used for settlement — if data cannot be had, the row is recorded as unresolvable rather than guessed.

## Regional lens: 10+3 macro research (14 economies)

A regional lens on top of the global core, defined in `lenses/asean3.json`. `macro.html` puts three things on one page: institutional output, regional macro signals, and written judgements.

- **Institutional releases**: all four AMRO RSS feeds (latest, press releases, speeches, 10+3 tag) are collected; the ASEAN Secretariat feed keeps only items matching research/data terms — it publishes a dozen courtesy-call items a day, and unfiltered they would flood the section.
- **Regional macro signals**: covers 14 economies — the 13 members of 10+3 (Brunei, Cambodia, Indonesia, Laos, Malaysia, Myanmar, the Philippines, Singapore, Thailand, Vietnam, plus China, Japan and Korea), with Hong Kong as a separately listed economy that is studied alongside them, does not take a member slot, and whose data is not merged with the mainland. Each member/economy connects to official releases from central banks / statistics offices / finance ministries (Google News `site:` queries); `region` is stored as a code, so grouping does not rely on names in headlines.
- **Two tiers of macro terms**: core terms (growth, prices, money, external accounts, labour) stand alone; weak terms (tax, trade, investment, index, survey) count only for official sources — without tiers, a story like "taxes paid for a coal boss's private jet" would enter the section on the word "tax".
- **Fetching and de-noising**: round-robin across economies, at most two items per country; empty titles, bare institution names, template pages and subscription pages have their own thresholds; new global-core sources do not enter this section.
- **Related judgements**: memos whose question hits fiscal and macro terms, with confidence and review date.
- **Structured indicators**: updated daily from the World Bank Indicators API — real GDP growth, CPI, current account (% of GDP), reserves in months of imports, ILO modelled unemployment, central government debt (% of GDP); each cell is labelled with its observation year; when the API fails the previous value is kept and marked stale; no interpolation, no zero-fill.
- **Country coverage**: shows the number of macro signals screened per country over the last 45 days and the latest date; this is a coverage hint for open-source intelligence, not a risk rating or a claim of complete monitoring.
- **Weekly research**: each week the cloud compiles the past 7 days of intelligence and annual indicators into an E#/D# evidence pack, applies open-economy macro, external vulnerability, fiscal space, monetary-policy trade-off and regional spillover frameworks, and produces a "core judgement — facts and divergence — transmission mechanism — risks and falsifiers — next week's watchlist" report archived on Pages.

The design draws on the country monitoring, regional / financial / fiscal monitoring and thematic studies published by AMRO; this is an independent automated research aid, not AMRO and not equivalent to its full mandate. Structured data are annual and the latest year differs across countries; debt coverage is incomplete, and a missing value does not mean zero or low risk. Definitions are printed at the foot of the page, not buried in code comments.

## Daily digest and signal ledger

### Daily digest (perception)

The home page is still the daily geopolitical intelligence brief: a market dashboard strip at the top (core rates and FX) and five sections — **Today's key points** (5), **Regional developments**, **Technology & industry**, **Finance & policy**, and **Signals worth watching** (3, each as phenomenon → why it matters → next observable indicator). The home page also carries a judgement-ledger summary (sub-forecasts due this week, readings closest to threshold, the settled record).

**Two pages, two jobs (de-duplication refactor, 2026-12-19).** The home page does "what happened today" — the daily digest plus the global rates/FX strip. Regional macro research does "10+3 research" — this week's core judgement → transmission mechanism → key readings → regional FX and risk signals → annual indicators → definitions. 10+3 regional FX appears once, on the macro page (the home page keeps a single pointer link), and the macro page no longer repeats "core rates / FX" internally. The weekly excerpt is structured: core judgements are cards tagged fact / inference, transmission is broken into shock → variable → impact → observable consequence, regional FX and risk signals share one table (signal is the last column), and annual indicators are collapsed by default.

### Signal ledger (memory)

Each digest writes its markdown and JSON to disk first, then makes a second, independent LLM call to extract structured signals (`signals.extract_day`: short timeout, single attempt). Failure degrades to `signals: []` and never changes the digest's exit code. The brief body is unchanged — continuation and closure live in the ledger and the page, not in the briefing text.

Each day's digest JSON gains a `signals` array, and the same rows are merged into `out/signals/ledger.json`, which accumulates across days. A ledger row:

| Field | Meaning |
|---|---|
| `id` | Stable 8-character hash of pillar + normalised title; the same signal yields the same id |
| `title`, `pillar` | Headline and one of the 8 pillars |
| `phenomenon`, `why`, `watch` | What is happening, why it is worth tracking, which observable indicator to watch next |
| `watch_rule` | Optional machine-checkable rule `{series, op, value, date}`; `op` is `>=` or `<=`, `series` must be on the forecastable whitelist |
| `evidence[]` | `{link, title, source, published, item_id}`; every signal needs at least one linked item |
| `first_seen`, `last_seen`, `days_seen` | First and latest date seen; distinct days counted (same-day reruns do not double-count) |
| `status` | `open` → `promoted` / `closed` / `dormant` |
| `question_slug`, `closed_reason` | Set on promotion to a question / on closure |
| `score` | Once a `watch_rule` is due: `{verdict: hit \| miss \| unresolved, checked_at, observed, observed_date, rule}` |

**Continuation and closure.** The extraction call sees the open ledger from the last 14 days (at most 12 rows) and may `continue` a row (refresh `last_seen`, `days_seen`, evidence), `close` it (must reference an existing open row and give a reason), or open a new signal. A closed or dormant signal that reappears as new reopens; `signals.py --close-stale` marks signals unseen for 21 days as `dormant` (marked, never deleted). `signals.py --backfill` can re-extract historical digests on demand; it is manual and off by default.

**Signal page and scorecard.** `signals.html` shows the ledger as a timeline — tracking / promoted / closed / dormant — with first→last dates, evidence links and close reasons. On the calibration page, signals with a `watch_rule` are judged automatically once due, using the same market series and `forecast.observation` logic as sub-forecasts: hit, miss, or unresolved (bad rule / no data), with a hit rate. Signals without a rule are not scored; changing a rule voids the old score and re-judges.

### Question promotion (commitment)

When the question pool runs dry, `question_pool.py` replenishes from the ledger instead of raw headlines. An eligible signal must be `open` and have `days_seen ≥ 2` **or** at least 2 evidence items with links. Promotion respects pillar quotas: fill the pillar with the fewest active questions first, cap active questions at 3 per pillar, and keep the handwritten seeds so every pillar has at least 1. One signal promotes to one question; the question must carry a `watch_rule` on the forecastable whitelist with a threshold and a date inside the horizon; at most 3 questions are promoted per replenish round. Promoted questions carry `source`, `signal_id`, `created_at` and `lineage` (first_seen, evidence), so a question traces back to its signal and the original source; the ledger row is written back with `status=promoted` and `question_slug`. If no signal qualifies, replenish falls back to the old raw-title path.

## Quick start

```bash
./run-collect.sh                     # collect, and evaluate trigger conditions
./run-digest.sh                      # today's digest (+ signals extraction and ledger merge)
./run-decide.sh "未来 90 天美联储是否再加息：DFF 相对泰勒规则与 2 年期隐含路径的偏离" --horizon 90 --slug fed-path
python3 -m render                    # build the static site in docs/
python3 macro_collect.py             # refresh the 10+3 annual indicator snapshot
python3 macro_weekly_report.py       # generate this week's sourced regional macro report
python3 forecast.py --settle         # settle due sub-forecasts and print the calibration summary
GEOINTEL_LLM_OFFLINE=1 python3 -m unittest discover -s tests   # run tests offline, no real LLM calls
```

Only the Python standard library and SQLite FTS5 are required. LLM calls go through the local magpie gateway at `127.0.0.1:3425`. (Tests are offline by default too: `tests/test_00_offline_default.py` sets the variable at import time.)

A question's `pillar` field selects which framework card is used; a manual single question without a pillar falls back to the old prompt, so previous behaviour is unchanged.

<br>

<details>
<summary><b>Components</b></summary>
<br>

| | |
|---|---|
| `taxonomy.py` | Pillars (8) and lens definitions: derives pillar and lenses from category/region/source without migrating old data |
| `frameworks/pillars.json` · `frameworks.py` | Framework card per pillar (theory / variables / transmission / leading indicators / historical analogues / pitfalls), injected into the prompt by pillar |
| `collect.py` | Concurrent fetching, fault-tolerant parsing, URL dedup; backoff on 429/5xx; failed sources summarised at the end |
| `store.py` | SQLite + FTS5; Chinese questions mapped to English search terms via `LEXICON`; fallback items marked `matched=False` |
| `market_collect.py` | Hard market data (FRED · ECB · Frankfurter, no key): policy rates, US Treasuries, FX, oil & gas, credit spreads, VIX, breakeven inflation, TIPS real yield, term premium (background), unemployment (background) |
| `forecast.py` | Automatic settlement of sub-forecasts (Brier ledger `forecasts.jsonl`) and calibration feedback into prompts |
| `signals.py` | Structured signal extraction (independent second LLM call), cross-day ledger merge, stale closing, and the watch-rule scorecard |
| `question_pool.py` | Replenishes the question pool by promoting eligible ledger signals under pillar quotas; falls back to raw titles when none qualify |
| `analysis_score.py` | Analysis score: grades reasoning quality (framework diagnosis / market disagreement / transmission evidence / drivers / probability derivation / change from previous memo) |
| `ledger_view.py` · `pillars_view.py` | Judgement-ledger page layer: home-page ledger strip, memo reasoning cards and sub-forecast table, track-record ledger and calibration; pillars page grouping |
| `macro_collect.py` | World Bank annual macro indicators; on failure keeps the last valid value and marks it stale |
| `macro_weekly_report.py` | E#/D# evidence-constrained 10+3 weekly report generation, citation validation and archiving |
| `digest.py` | Daily digest |
| `decide.py` | Decision memos (fixed framework structure); structure and analysis scores computed on save |
| `watch.py` | Trigger conditions: keyword groups, exclude terms, LLM re-check, alert de-duplication |
| `score.py` · `review.py` | Structure score, scenario Brier and calibration |
| `en_site.py` | English edition: four pages from the same live data (`/en/index.html`, `/en/macro.html`, `/en/track-record.html`, `/en/methodology.html`) plus English weekly and quarterly archives |
| `render/` | Offline-readable static site (common / digest / decisions / track_record / macro modules), single-file CSS, no external links; 6-item navigation, remaining pages in the footer |
| `llm.py` | Gateway client: retries with doubled budget, switches model on failure; falls back to a backup OpenAI-compatible endpoint if the local gateway is down |

</details>

<details>
<summary><b>Trigger conditions</b></summary>
<br>

```json
{
  "id": "t2", "type": "count", "threshold": 2,
  "keyword_groups": [
    ["netherlands", "japan", "south korea"],
    ["adopts", "aligned with us", "implements"],
    ["export control", "export restrictions"]
  ],
  "exclude_keywords": ["education", "exam"]
}
```

Any term in a group satisfies that group; all groups must match. Any `exclude_keywords` hit excludes the item. ASCII terms match on word boundaries with plural forms; CJK terms match as substrings. The legacy `keywords` form is still supported. A `value`-type trigger bound to a `series` is evaluated automatically from market data; otherwise it is listed as "needs manual reading".

Sub-forecasts (`forecasts`) work the same way: they may only use daily series from the hard-data table, with a settlement date of generation date + horizon (7 / 30 / 90 days).

</details>

<details>
<summary><b>Configuration &amp; operation</b></summary>
<br>

| Environment variable | Effect |
|---|---|
| `GEOINTEL_WATCH_LLM_VERIFY=1` | Enable LLM semantic re-check for alerts (same as `--llm-verify`); off by default |
| `GEOINTEL_ALERT_WEBHOOK` | Feishu bot; pushes newly activated triggers only, retries next round on failure |
| `GEOINTEL_LLM_BASE_URL` | Backup OpenAI-compatible endpoint (e.g. `https://api.deepseek.com`); used automatically when the main gateway fails |
| `GEOINTEL_LLM_API_KEY` | Key for the backup endpoint; no Authorization header if unset |
| `GEOINTEL_LLM_MODEL` | Model name for the backup endpoint (e.g. `deepseek-flash`); fallback activates only when all three are set — leaving them unset keeps old behaviour |
| `GEOINTEL_ARTIFACTS_DIR` | Generated-artifacts clone directory; defaults to sibling `geointel-artifacts`, cloned on first publish if missing |
| `GEOINTEL_DB` | Intelligence database path; defaults to `data/intel.db` in the repo |

Example backup endpoint (DeepSeek; the implementation is vendor-neutral — switch providers by changing these three values):

```bash
export GEOINTEL_LLM_BASE_URL="https://api.deepseek.com"
export GEOINTEL_LLM_MODEL="deepseek-flash"
export GEOINTEL_LLM_API_KEY="<your-deepseek-api-key>"   # get one from DeepSeek; never write a real key into any file or commit
```

| timer | schedule | |
|---|---|---|
| `geointel-collect` | every 2 hours | collect · evaluate · publish |
| `geointel-digest` | 01:30 UTC | daily digest (+ signal scoring and stale closing) |
| `geointel-watch` | 00:45 UTC | trigger evaluation fallback |
| `geointel-decide` | 01:00 UTC | rotate one memo per day (through `questions.json`; 15 questions today) |
| `geointel-market` | 00:10 UTC | refresh market data and settle due sub-forecasts |
| `geointel-macro-daily` | 00:15 UTC | refresh 10+3 annual indicators, render and publish the macro page |
| `geointel-macro-weekly` | Sundays 03:00 UTC | generate the sourced regional macro report and update the archive |

Runs on the cloud machine, driven by systemd user timers; after suspend, `Persistent=true` catches up. The timers above are installed only after running `install-geointel.sh`; the configs in the repo do not mean they are deployed remotely.

Generated artifacts (`docs/`, `out/`, `scores.jsonl`, `forecasts.jsonl`, `questions.json.state.json`) do not enter `main` (excluded in `.gitignore`, kept locally): `publish.sh` syncs them to the sibling `geointel-artifacts` clone and pushes the `artifacts` branch; GitHub Pages serves from `artifacts:/docs`. The artifacts directory can be overridden with `GEOINTEL_ARTIFACTS_DIR` and is cloned automatically on first publish if missing.

</details>

<details>
<summary><b>Publishing &amp; branches</b></summary>
<br>

`main` has two layers of protection.

**1. The `protect-main` ruleset (GitHub side)**: no branch deletion, no force-push, linear history required (no merge commits). **The bypass list is empty — it applies to repository admins too** (with classic branch protection, unticking "include administrators" lets admins bypass every rule, which is no protection at all).

**2. A push-time check gate (before push)**: pushing `main` first runs `prepush_check.sh` — ruff, mypy and unit tests, with the same versions and arguments as CI. Installed on both the local and cloud machines. The three checks are **tiered by availability**: tests must pass; ruff/mypy run if installed and are explicitly reported as skipped if not — a missing tool on a new machine should not stall automatic pushes.

One-time cloud setup (versions must match CI, see `.github/workflows/test.yml`):

```bash
python3 -m pip install --user --break-system-packages "ruff==0.15.11" "mypy==2.4.1"
```

(Ubuntu's PEP 668 rejects a plain `--user` install; `--break-system-packages` with `--user` writes only to `~/.local` and leaves system packages alone.)

Why CI gates are not GitHub required status checks: **103 of 353 commits on `main` are authored by the cloud machine identity `geointel@local`** — the cloud machine is a first-class developer machine. Required checks plus "PRs required" would cut off its automatic pushes immediately, and adding the cloud machine to the bypass list would fail for the same admin identity (it uses the repository owner's credentials). Neither path works, so the gate sits **at push time**.

- **Cloud machine**: `publish.sh` calls `./prepush_check.sh` before pushing `main`; on failure it does not push and records `rc=1` in health. Generated artifacts were already synced in earlier steps, so **the site still updates; only the code push is blocked**.
- **Local machine**: `git config core.hooksPath hooks` enables `hooks/pre-push`, which **only triggers when pushing `main`**; pushing `artifacts` or tags is not blocked (regenerable output — blocking it would stop the site from updating).
- **Emergency skip**: `PREPUSH_SKIP=1 git push` (prints a trace that the push was not test-verified).
- **Generated files do not enter `main`**: `docs/` and `out/` are synced by `publish.sh` to the `artifacts` branch; GitHub Pages serves from `artifacts:/docs`. `artifacts` has no non-fast-forward protection (the cloud machine rebases and fast-forwards it).

</details>

<details>
<summary><b>Design</b></summary>
<br>

The site is a report for people to read, not a dashboard: operational numbers stay off the page; sources are compressed into small grey text; probabilities render as a number with a hairline, so 50% is half a line. Single-column report layout, serif headings, 6-item navigation, dark mode and print styles included.

</details>

<br>

<p align="center"><b>Judgement on record, settled on schedule.</b><br><sub>Read the world first, then write the judgement.</sub></p>

<p align="center"><sub>Probabilities and scores in the banner are illustrative. The real record is on the <a href="https://greatbeing.github.io/geointel/track-record.html">Track record</a> page.</sub></p>
