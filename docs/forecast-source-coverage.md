# Forecast Lab: public source coverage, December 19, 2026

**No additional historical or next-quarter forecast coverage from this capture.**
Four public releases support a local importer check for rate level, rate change
and inflation. All were retrieved after the December 18 decision time. They are
too old for the next scheduled decision on March 18, 2027. Do not backdate
retrieval, fill gaps with zero or count this as a real-signal model comparison.

This bounded [M13/M17 review](superpowers/specs/2026-12-19-forecast-lab-design.md)
used unauthenticated public reads at no charge. No accounts, paid feeds,
click-through agreements or new dependencies. It did not inspect the pilot,
holdings, SEC feature inputs or price histories. Provider examples below
identify checks, not portfolio membership. An unsuccessful probe does not
establish that no provider exists.

## What the public releases support

| Input | Direct read and control | Limit |
| --- | --- | --- |
| `rate` | Two HTTP 200 [FOMC statements](https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm). Use the announced **upper bound** of the federal funds target range, divided by 100. Period is announcement day. The [Board's reuse notice](https://www.federalreserve.gov/disclaimer.htm) covers Board information unless marked otherwise. | Change is the difference between consecutive announcements, not a daily effective rate or a fixed monthly change. Maximum period ages: 31 days for the level, 62 for the preceding observation. |
| `inflation` | Two HTTP 200 [BEA Personal Income and Outlays releases](https://www.bea.gov/news/archive). Use the original headline PCE price index year-over-year percentage divided by 100, with month-end period. [BEA permits reuse unless noted](https://www.bea.gov/help/faq/147). | First prints only; no revised time series or complete revision history. Maximum age 75 days. A separate direct [BLS CPI](https://www.bls.gov/news.release/cpi.nr0.htm) request returned HTTP 403. Do not mix CPI and PCE. |

The private observations use the release times printed on the documents,
converted from explicit EDT or EST to UTC. These are publisher timestamps,
not measured first network availability. `retrieved_at` records local UTC
immediately after each completed read. Each distinct period starts at revision
1. A correction needs a new ID, later release time and a link to the previous
version for that period. No correction timing was inferred. Keep one series
per macro kind: the importer groups on kind and instrument, not series label.

## Sources excluded from real estimates

| Feature | Public check | Missing evidence |
| --- | --- | --- |
| Credit spread | The Board's [monthly CSV](https://www.federalreserve.gov/econres/notes/feds-notes/ebp_csv.csv) returned `date` and `gz_spread` alongside model outputs. The [method note](https://www.federalreserve.gov/econres/notes/feds-notes/updating-the-recession-risk-and-the-excess-bond-premium-20161006.html) describes variable posting times and revisions. | No per-vintage release instants or revision chain in the file. A target posting schedule is not proof of publication. Require a spread observation no more than 14 days old; do not substitute the excess bond premium. |
| Earnings surprise | [Shell's consensus page](https://www.shell.com/investors/results-and-reporting/consensus-estimates.html) was reachable. The direct [Vara table](https://vara-services.com/shell/) request returned a challenge, not a usable historical export. | No retained pre-release diluted USD/share snapshot with verified rights, matching period and split basis. Retrieval must strictly precede **original** EPS publication, not a later correction. Today's download cannot satisfy this for past announcements. |
| Guidance revision | Direct [AbbVie](https://investors.abbvie.com/static-files/be9893c7-d9c2-4dac-873f-172229de9ab0) and [Lilly](https://investor.lilly.com/node/53191) requests returned HTTP 403. The issuer news example below disclosed cash-flow and profitability guidance, not a verified pair of diluted EPS releases. | Restating an old range in a new exhibit does not prove the old timestamp. Need two permitted, independently dated same-period USD/share ranges, comparable diluted accounting and split basis, and a `supersedes` link. Target period must not have ended before the cut; latest publication at most 120 days old. |
| Sector-relative strength | Direct [MSCI GICS](https://www.msci.com/indexes/index-resources/gics) request returned a challenge. Published historical structures describe categories, not issuer membership histories. See [MSCI's notice](https://www.msci.com/legal/notice-and-disclaimer). | No authorized effective-dated assignments including changes and exits. Need membership within 365 days and the matching adjusted sector index window ending on the cut. Do not project current classifications backward. |
| News | A dated [issuer news release](https://investor.t-mobile.com/news-releases/news-release-details/t-mobile-delivers-strong-account-and-arpa-growth-translating) was readable with an offset-bearing `datePublished`. | No verified permission to retain and process the text. The event also falls outside the 30-day December window. An issuer release does not establish independent news coverage. |
| Transcript | [Issuer call transcript](https://www.microsoft.com/en-us/investor/events/fy-2026/earnings-fy-2026-q4) readable. The issuer distinguishes prepared remarks from the later complete transcript. | Call time does not establish transcript publication. No verified transcript posting instant and use/retention grant. Both text kinds require a stable event ID, eligible version and period within 30 days. Absence is not neutral sentiment. |

## Private integration and verification

The optional UTF-8 array is `.local/forecast-sources/observations.json`.
The four original HTML responses sit beside it. Each record includes its
locator, release version, rights reference, raw filename and SHA-256. Verify
the raw bytes separately: the [vintage reader](../research/forecast/signals_vintages.py)
checks the record digest (SHA-256 of sorted compact JSON without `digest`),
not the external file or the rights assertion. Keep all five files out of Git.

For an operator-reviewed fresh base dataset, the [local CLI](../research/forecast/__main__.py)
accepts `import <base.json> --signals .local/forecast-sources/observations.json`.
It saves a dataset; this review only exercised decoding and
[enrichment](../research/forecast/signals.py) in memory. The control was the
same empty-feature example row without added observations. No journal write,
model fit, activation or forward registration.

| Cut at 22:00 UTC | Result in both `reconstruction` and `as_of` |
| --- | --- |
| December 18, 2026 | No eligible receipt: retrieval after cutoff. |
| December 21, 2026 | Diagnostic row only, **not a quarterly signal**. Four records passed intake; three distinct receipts supplied `macro_rate`, `macro_rate_change` and `macro_inflation`. No spread. |
| March 18, 2027 | Rate, rate change and inflation stale; spread missing. |

All four raw hashes matched. The existing [fictional signal tests](../tests/test_forecast_signals.py)
passed (64 cases). They check calculations and refusals, not provider coverage.
For real replay, supply contemporaneous authorized captures with original
retrieval evidence. For a future decision, capture fresh releases before the
cutoff and recheck rights, revisions and freshness.
