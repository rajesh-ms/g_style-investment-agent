# Follow-ups on a verified comparison

Use the [practice workspace](../README.md#try-archived-filings). Choose
**Archived filings**, ask the margin question, then enter a follow-up.
Select **Preview follow-up**, inspect it, then **Confirm follow-up**. The
saved URL includes both `run` and `study`. Replay rechecks the parent,
original files, calculation, selected operation, claims and references
without a provider. Use **Parent run** to return. A retry with the same
submission ID and request reopens the receipt.

Local mode recognizes figures, calculations, sources and management
explanations. It is a deterministic convenience, not a language model.
Unsupported follow-ups abstain. Missing attribution retains the calculation
but withholds the explanation. The optional Copilot mode sends the displayed
question and routing instructions to a locally configured bridge that may
forward them off-device. Do not include private information. No report
contents, feedback, paths or positions are added to the request. Python
supplies the evidence and all numbers. Failure is recorded, never silently
retried locally.

The service uses `http://127.0.0.1:4142/v1/responses` only, without proxies
or redirects. `RESEARCH_MODEL` selects the authorized model. Point
`RESEARCH_COPILOT_KEY_FILE` to the local bridge key if not using the standard
Windows installation. An empty setting disables credential access. Never
use an account token, paste secrets into a question or commit credentials.

## Reviewed source

Set `RESEARCH_REVIEWS` to the root containing `<set_id>/review.json`. The
[example](../fixtures/filings/example-02/review.json) is separate from the
filing manifest. Use the second eligible original's accession, exact primary
hash, availability, issuer, CIK, both period ends and the unique paragraph
ID. Verify the plain paragraph and supported claim before setting `approved`.
It must be visible, unique and match exactly. The initial parser recognizes
explicit attribution to selling prices or freight costs in the documented
example form; it does not infer causality from arbitrary prose. The excerpt
is shown as management's statement, not proof.
