# Archived Filing Research Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Answer the existing operating-margin question from two archived annual filings and show why a later amendment does or does not affect the result.

**Architecture:** An offline importer validates one reviewed filing set and freezes its documents by SHA-256. FastAPI selects eligible documents, reconciles annual XBRL values with reviewed statement cells, reuses the exact M01 calculation and records a versioned snapshot in the existing SQLite journal. Next.js renders the saved verdict and citations; it never reads local paths or calculates margins.

**Tech Stack:** Python 3.12, Pydantic, FastAPI, SQLite, pytest, Next.js App Router, TypeScript and Playwright. Use `lxml` for local XML and HTML parsing and `tzdata` for consistent `America/New_York` handling on Windows. No provider SDK.

**Spec:** [Approved M02 design](../specs/2026-12-18-filing-research-design.md) · [Roadmap](../../roadmap.md) · [M01 compatibility contract](2026-12-18-first-research-loop.md)

**Implementation status:** `feat/m02-archived-filings` implements the offline path. Clean verification: 141 Python tests passed, one opt-in private check skipped, 14 browser tests passed, production build and type check passed. The fictional four-case rehearsal passed. **Step 5.6 is open:** when explicitly enabled, the private check failed before the first case because the original documents and reviewed manifest are unavailable. See the [import guide](../../filing-import.md) to complete private acceptance. These results do not establish real-issuer compatibility.

## Global Constraints

- Use exactly one US issuer, two consecutive calendar fiscal years with USD statements, and one amendment that explicitly leaves the financial statements unchanged.
- **05:00 UTC on the calendar day after the filing date**, never earlier than acceptance. This is an eligibility policy, not an assertion about dissemination.
- Never fall back to synthetic numbers for a failed filing request. Keep M01 as the default; preserve its issuer checks, saved links, answers and feedback.
- Do not save ineligible rows, their contents or their hashes in the run. Do not execute filing content.
- No live downloads, refresh, provider credentials, broker, personal holdings or candidate activation. Only fictional examples, tests and documentation enter Git.
- Ask Matt workflow: implement each behavior through the agreed import, run/replay, feedback and browser interfaces. For each case below, write the test, observe the intended failure, implement the smallest change and rerun before starting the next case. Review standards and spec independently before handoff.

## Review Focus

1. Importing an incomplete, modified or out-of-folder document must not enable the set or damage an older one (Task 1).
2. A plausible segment value, prior-year comparative or twice-scaled value must not become a financial fact (Task 2).
3. Friday filing dates, UTC offsets and future amendments must not leak information across a cutoff (Task 3).
4. An old run must replay from archived bytes even without the import folder; corrupted evidence must not republish metrics (Task 4).
5. A failed, stale or unavailable selection must never show the wrong issuer, old numbers or a synthetic substitute (Task 5).

---

## Work map and baseline

Execute on a new feature branch from the approved plan commit on `docs/m02-filing-design`. It includes M01 commit `7d6fd54`; `main` alone does not. Keep unrelated local changes. Commands assume repository-root PowerShell with `.\.venv\Scripts\Activate.ps1` active. Run `python --version`, `python -m pip check`, `python -m pytest -q -W error` and `npm.cmd --prefix web run typecheck` first. Expect Python 3.12, no dependency failures, all existing tests green and no TypeScript errors.

Use a new temporary database, import folder and archive per test. The fictional `EXAMPLE-02` set uses an invented CIK, two 10-Ks and one 10-K/A. The two annual XBRL files also contain segment and comparative distractors. All specimen HTML, XML and indexes must be authored locally, not copied from real reports.

| Role | Fiscal end | Filing date | First eligible (UTC) | Reviewed revenue / operating income, USD millions |
| --- | --- | --- | --- | --- |
| First original | 2023-12-31 | 2024-02-15 | 2024-02-16 05:00:00 | 100 / 10 |
| Second original | 2024-12-31 | 2025-02-14 | 2025-02-15 05:00:00 | 125 / 15 |
| Amendment to second | 2024-12-31 | 2025-05-02 | 2025-05-03 05:00:00 | No replacement amounts |

### Task 1: Import a reviewed set without network access

**Files:** Create `research/filings/__init__.py`, `research/filings/archive.py`, `research/filings/__main__.py`, `tests/conftest.py`, `tests/test_filing_import.py` and `fixtures/filings/example-02/` (manifest, three indexes, three primary HTML documents and two XML instances). Update `pyproject.toml` and `requirements-dev.lock`.

**Interfaces:** `import_set(manifest_path: Path, archive_root: Path) -> str` returns the opaque set ID or raises `InvalidSet`. `FilingArchive(root: Path).read_blob(sha256: str) -> bytes` verifies the digest on every read. `FilingArchive.load(set_id: str) -> ReviewedSet` returns the validated catalog entry with a pair of `AnnualFiling` records and one `Amendment`. `python -m research.filings import <manifest> --archive <root>` calls the same importer; nonzero on refusal. No HTTP upload route.

- [x] **1. Write `test_import_freezes_reviewed_bytes`.** A fixture copies the fictional set to `tmp_path`, without reading the real workspace archive. Use a known document digest from the test manifest.

```python
assert import_set(manifest, archive) == "example-02"
original = instance.read_bytes()
instance.unlink()
assert FilingArchive(archive).read_blob(expected_digest) == original
```

- [x] **2. Run red.** `python -m pytest tests/test_filing_import.py -q` must fail on the absent importer, not on the fixture.
- [x] **3. Implement the manifest and import.** Add `lxml` and `tzdata` to the project and refresh the lock in the isolated environment. Use strict models, reject duplicate JSON keys. Require `set_id` (full match `[a-z0-9][a-z0-9-]{0,63}`), `issuer`, ten-digit `cik`, `periods`, `policy`, `review` and `filings`. Review records permitted use, retention, coverage, date precision, acquisition method, cost and a positive review decision. Each filing has form, accession, fiscal dates, acceptance with offset, filing date and documents (`role`, SEC URL, relative path, digest, retrieval instant). Each annual mapping names a concept, expected USD value, reviewed statement table/row/year cell and scale, bound to the primary hash. An amendment names its original accession, scope, primary hash and explanatory-note text locator.
- [x] **4. Verify the archive boundary.** Require one index and primary per filing and one instance per original. Match index CIK, accession, form, filing and period dates, acceptance and listed document names. Reject missing, aliased or escaping paths, invalid digests, SEC block notices and incomplete reviews. Validate all bytes before making a set selectable. Store blobs under `blobs/<sha256>`; publish immutable `sets/<set_id>.json` last. Reimporting an identical set succeeds; a changed manifest needs a new ID. Never fetch a URL. Only the configured set is selectable; archived bytes remain available to older runs.
- [x] **5. Test each refusal.** In `test_import_rejects_invalid_set`, mutate one condition at a time, assert `pytest.raises(InvalidSet)` and `assert not (archive / "sets/example-02.json").exists()`. In `test_changed_set_preserves_original`, assert the old blob and manifest remain unchanged. Test CLI success and failure with the same local inputs.
- [x] **6. Run green and commit.** `python -m pytest tests/test_filing_import.py -q`, `python -m pip check` and `python -m pytest -q` exit zero. Install `requirements-dev.lock` in a fresh Python 3.12 environment and repeat `pip check`. Commit `Import reviewed filing documents into an offline archive`.

### Task 2: Resolve and reconcile four annual facts

**Files:** Create `research/filings/facts.py` and `tests/test_filing_facts.py`. Reuse `research/margins.py::metrics` without changing M01 verification.

**Interfaces:** `read_annual(archive: FilingArchive, filing: AnnualFiling) -> AnnualFacts` consumes Task 1 records. Each `FilingFact` carries CIK, accession, exact dates, field, qualified concept, context ID, USD unit, original decimal amount, statement cell and scale, instance and primary hashes and a stable locator. `verify_fact(archive: FilingArchive, fact: FilingFact) -> None` resolves the locator independently; bad evidence raises `InvalidEvidence`.

- [x] **1. Write `test_annual_facts_use_consolidated_context`.** Use the second original, including its prior-year and segment distractors.

```python
facts = read_annual(archive, second)
assert facts.revenue.amount_usd == Decimal("125000000")
assert facts.operating_income.amount_usd == Decimal("15000000")
assert facts.revenue.period_end == date(2024, 12, 31)
assert facts.revenue.accession == second.accession
```

- [x] **2. Run red.** `python -m pytest tests/test_filing_facts.py -q` fails on missing fact resolution.
- [x] **3. Implement resolution.** Parse offline with external entities, DTD loading and network access disabled. Match namespace URI and local name, not prefix. Resolve entity, January–December duration and simple ISO USD measure; exclude dimensions, quarter/instant contexts and nil or nonfinite values. Require the reviewed total-revenue and operating-income concepts. Use exact decimal USD from the instance. Apply the statement display scale once to the reviewed cell, never to the instance. Support separators, parentheses and whitespace; check the year header, row label and value in the archived primary document.
- [x] **4. Add `test_invalid_fact_is_not_publishable` cases.** Wrong issuer, only segment data, comparative-only period, unrelated income concept, duplicate conflicting elements in one document, wrong currency, scale or edited cell must each raise `InvalidEvidence`. In `test_locator_must_resolve_original_value` replace a valid locator with the other field's locator and assert `pytest.raises(InvalidEvidence)` on `verify_fact`. Use valid hashes for the altered test documents so these cases reach the resolver.
- [x] **5. Run green and commit.** `python -m pytest tests/test_filing_facts.py -q` and `python -m pytest -q` pass. Commit `Reconcile annual XBRL facts with reviewed statement cells`.

### Task 3: Select evidence and apply amendment policy as of the cutoff

**Files:** Create `research/filings/snapshot.py`, `research/filings/evaluation.py`, `tests/test_filing_snapshot.py`.

**Interfaces:** `select_snapshot(archive: FilingArchive, set_id: str, decision_at: datetime) -> FilingSnapshot`; `evaluate_filing(archive: FilingArchive, snapshot: FilingSnapshot) -> FilingResult`. Result includes the answer, verified inputs, eligible filing summaries and reviewed events. Use policy `filing-day-plus-one-0500z/v1`, evidence `annual-filings/v1` and the unchanged `operating-margin/v1` formula. Snapshot records contain all eligible mappings needed for replay, never a pointer to the current set definition.

- [x] **1. Write `test_filing_cutoff` as a table.** For each UTC or offset-aware instant assert the eligible count, status and exact delta (or no metrics).

```python
cases = [
    ("2025-02-15T04:59:59Z", 1, "abstained", None),
    ("2025-02-15T05:00:00Z", 2, "verified", "2.0"),
    ("2025-02-15T00:00:00-05:00", 2, "verified", "2.0"),
]
```

- [x] **2. Run red.** `python -m pytest tests/test_filing_snapshot.py -q` fails on missing selection.
- [x] **3. Implement time and identity rules.** Compare aware instants after UTC normalization. Interpret index acceptance in New York time with the date-specific offset; validate the manifest's offset against that time. Permit acceptance on a prior date; reject absent, inconsistent or ambiguous times. Apply the approved calendar-day cutoff including equality and never admit a document before acceptance. Sort eligible records deterministically. Exclude future accessions, URLs, hashes, review notes and values from serialization. Assert `at_utc == at_offset`. In `test_future_amendment_cannot_change_earlier_run`, create two independent temporary archives with the same opaque ID and different future amendment bytes and matching updated review hashes. Assert `earlier_a == earlier_b` and `later_a != later_b`. Never hash the full set manifest into a run.
- [x] **4. Implement publication.** Verify all four locators. Adapt the two validated USD pairs to `metrics` in fiscal order. Assert `("10.0", "12.0", "2.0")`, four unique citations and no causal interpretation. A missing period, zero revenue or independently valid unresolved conflict yields `abstained`. Invalid evidence yields `blocked`. Neither returns metrics or calculation inputs. Exercise a rounding case where subtracting displayed percentages is wrong.
- [x] **5. Write `test_amendment_boundary` and run it red.** At `2025-05-03T04:59:59Z` expect no events. At `05:00:00Z` expect a different eligible list, exactly one `non_financial` event with a note citation, identical metrics and unchanged original citations. Recheck the target accession, note location and reviewed hash. `restatement`, `withdrawal` and `uncertain` block from that instant, even if there are no replacement facts. Test each status against the previous instant.
- [x] **6. Run green and commit.** `python -m pytest tests/test_filing_snapshot.py -q` and `python -m pytest -q` pass. Commit `Apply point-in-time eligibility and reviewed amendment scope`.

### Task 4: Save and verify filing runs through the existing journal

**Files:** Modify `research/journal.py`, `research/api.py`; create `tests/test_filing_runs.py`, `tests/fixtures/m01-run.json` (a frozen fictional M01 record and receipt from the pre-M02 version).

**Interfaces:** Extend `create_app(db_path: Path, source_path: Path, *, archive_root: Path | None = None, filing_set_id: str | None = None)`. Use local `RESEARCH_ARCHIVE` (default `.local/filings`) for storage and optional `RESEARCH_FILING_SET` for new requests. `GET /filing-sets` returns zero or one selectable `{set_id, issuer, periods}` entry. Accept optional `filing_set_id` in `POST /runs`; omission preserves M01. No paths, URLs or free-form financial inputs from clients. Reuse `GET /runs/{id}`, `POST /runs/{id}/replay` and both feedback routes.

- [x] **1. Write `test_filing_run_survives_restart`.** Import, create a run after the amendment, remove the staging folder and set catalog entry, and reopen with the same database and archive but no active set. Use a separate temporary archive per test.

```python
assert reopened.get(url).json() == saved
replay = reopened.post(f"{url}/replay").json()
assert replay["replay_status"] == "matched"
assert replay["answer"] == saved["answer"]
assert len(replay["inputs"]) == 4
```

- [x] **2. Run red.** `python -m pytest tests/test_filing_runs.py -q` fails on absent filing support.
- [x] **3. Implement the versioned branch.** Use an explicit tagged object in `runs.sources` for filings; retain the original list format, digest and verifier for synthetic rows. Hash canonical, eligible-only snapshot JSON including decision time, policy, versions, reviewed mappings, eligible digests and event decisions. Persist in one transaction before returning 201. Expose a `filing` object with `set_id`, issuer, fiscal dates, policy, evidence version, eligible documents and reviewed events. Replay returns the same shape plus verified inputs with exact USD strings. Never include raw HTML, local paths or future-document metadata. Validate the digest and recompute the complete answer and citations on both read and replay.
- [x] **4. Test errors and compatibility.** Unknown or disabled set → 404, malformed ID or extra client path → 422. Changed or missing archived bytes, altered verdict, unsupported version or digest mismatch → 409 with no metrics. For an early run assert the serialized saved snapshot excludes the second accession and digest. Load the frozen M01 record into a temporary journal, verify the original URL and receipt, then test filing feedback with a retried UUID. The original answer and receipt count must remain stable.
- [x] **5. Run green and commit.** `python -m pytest tests/test_filing_runs.py tests/test_runs.py tests/test_feedback.py -q` and `python -m pytest -q -W error` pass. Commit `Persist and replay archived runs alongside synthetic history`.

### Task 5: Inspect filings in the browser and reconcile the private case

**Files:** Modify `web/app/page.tsx`, `web/app/evidence.tsx`, `web/app/research.ts`, `web/app/globals.css`, `web/next.config.ts`, `web/playwright.config.ts`, `web/tests/research.spec.ts` and `README.md`. Create `web/tests/filings.spec.ts`, `web/tests/journal.ts` (shared isolated database setup), `tests/test_private_filings.py` and `docs/filing-import.md`.

**Interfaces:** Same-origin `/api/filing-sets` proxies the catalog. Reuse `/api/runs` and `?run=<id>`. Derive issuer, period captions and provenance from the saved response, not the current selector. No selector when unconfigured. Never show a synthetic label or synthetic defaults on a filing result.

- [x] **1. Write the Playwright journey.** Configure only the fictional archive in the test server; never inherit a private archive. Test the empty catalog separately. Preserve per-test database isolation for both spec files.

```typescript
await page.getByLabel("Source").selectOption("example-02");
await page.getByLabel("Decision time (UTC)").fill("2025-05-03T05:00:00");
await page.getByRole("button", { name: "Ask", exact: true }).click();
await expect(page.getByText("Historical reconstruction", { exact: true })).toBeVisible();
await expect(page.getByText("+2.0 percentage points", { exact: true })).toBeVisible();
```

- [x] **2. Run red.** `npm.cmd --prefix web run test:e2e -- --grep "archived filings"` fails on the missing selection or display, not server startup. Stop only project-owned preview servers before testing.
- [x] **3. Implement and test the result view.** Start with **Synthetic demo**. **Archived filings** displays fiscal dates, the cutoff rule and issuer. **Show calculation** offers both divisions and four field locators. **Inspect filings** lists eligible accessions, source references, dates and the reviewed amendment decision. Render only escaped text. Check a keyboard journey, narrow viewport, reload without catalog, receipt retry, unsupported question and early cutoff. A 409 clears numbers and stale evidence; a failed catalog or submission must not silently submit synthetic data. Use only fictional screenshots.
- [x] **4. Write the opt-in private acceptance test.** With no private configuration, skip this single test explicitly. With `RESEARCH_ACCEPTANCE_DIR` set, missing originals or expectations are failures. Read an independent local `expected.json` with four source values, fiscal dates, accessions, ratios, unrounded delta and four decision-time cases. Compare saved and replayed responses against those literals, including amendment scope and citation identities. Check unrounded results independently from the replayed input fractions, not by subtracting displayed percentages. Use a temporary journal and no network. Keep output free of source data; record verdict counts and discrepancies locally. The public suite cannot establish private acceptance.
- [x] **5. Verify cleanly.** Run `npm.cmd --prefix web ci`, `python -m pip check`, `python -m pytest -q -W error`, `npm.cmd --prefix web run build`, `npm.cmd --prefix web run typecheck`, `npm.cmd --prefix web run test:e2e`. All must exit zero. Document local import, archive backup, selection, disabling a set without losing replay, and the distinction between eligibility and actual release time.
- [ ] **6. Verify privately when all eight files are available.** Follow the ignored source worksheet. Validate the reviewed manifest and run `python -m research.filings import .local/m02-reference/manifest.json --archive .local/filings`. Set `$env:RESEARCH_ACCEPTANCE_DIR = (Resolve-Path .local/m02-reference).Path` in the test shell, then run `python -m pytest tests/test_private_filings.py -q`. Expect one pass, **no skips**; three verified comparisons, one abstention and zero blocked comparisons in the four historical cases. Verify the synthetic withdrawal blocks separately. If originals or review evidence are unavailable, leave this item open and report that limitation.
- [x] **7. Review and publish.** Verify `git diff --check`, `git status --short` and the complete set of tracked paths. Exclude real issuer details, journals, credentials, snapshots, screenshots and private review notes. Commit `Inspect verified filing evidence and preserve synthetic workflows`. Run independent standards and spec reviews, fix material findings test-first, rerun verification and push the feature branch to the confirmed origin. Do not merge, deploy or begin M03.
