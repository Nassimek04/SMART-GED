# Groq LLM Integration

## Architecture

Hybrid analysis pipeline in `AnalysisService._execute_analysis`:

```
extracted text → GroqLLMClient.analyze (if enabled+configured)
               → Pydantic + business validation → suggestions
               ↘ GroqAnalysisError (disabled/missing_key/timeout/
                 rate_limited/invalid_output/api_error)
                 → deterministic NLP (existing, unchanged) → suggestions
```

The actual provider is always persisted (`provider`, `model_id`,
`analysis_outcome`, `fallback_reason`, `duration_seconds`, token
counts, `evidence`, `analysis_run_id`) on the analysis record and in
the traceability event. Deterministic results are **never** reported
as Groq results (`provider="deterministic"`,
`analysis_outcome="fallback"` when Groq was attempted and failed).

## Model choice

Default `openai/gpt-oss-20b` (configurable via `GROQ_MODEL`): supports
Groq strict structured outputs (`strict: true`, constrained decoding).
Observed live constraint: strict mode miscompiles `anyOf` enum+null
for the nullable category field (HTTP 400 `json_validate_failed`), so
the schema uses plain `string|null` for it and category IDs are
validated server-side instead (unknown ID ⇒ whole LLM output rejected
⇒ deterministic fallback).

## Configuration

Centralized typed settings (`app/core/ai_config.py`, `SecretStr` key):

| Variable | Default |
|---|---|
| `GROQ_API_KEY` | _(empty)_ — backend `.env` only, never committed/exposed |
| `GROQ_ENABLED` | `false` |
| `NLP_PROVIDER` | `groq` (engaged only with `GROQ_ENABLED=true` + key) |
| `GROQ_MODEL` | `openai/gpt-oss-20b` |
| `GROQ_TIMEOUT_SECONDS` | `30` |
| `GROQ_MAX_RETRIES` | `1` |
| `GROQ_MAX_INPUT_CHARS` | `12000` (explicit truncation marker in prompt) |

No key is required for startup or ordinary tests. The synchronous SDK
runs inside FastAPI's threadpool for sync endpoints (event loop not
blocked), with the SDK timeout plus bounded retries as the budget.

## Structured output contract

Strict JSON Schema (all fields required, `additionalProperties:false`,
null unions for optionals): predicted category id, uncalibrated
confidence 0–1, category evidence, description, keywords, entities,
and `fields[]` (`name`, `value`, verbatim `evidence`). Every response
is revalidated: Pydantic shape, category must exist in the active DB
categories, field names must belong to the predicted category, values
must pass the existing `_check_field_type` (types + list options), and
evidence must appear in the document text (accent-insensitive).
Invalid fields are dropped; an unknown category rejects the whole
LLM output to fallback. Missing values stay absent — never invented.

## Hybrid fallback

Deterministic NLP (`nlp.py`) is untouched and remains the fallback
for: disabled provider, missing key, timeout, rate limit, API errors,
invalid JSON/schema/business output, empty text (never sent).
Retries are bounded (`GROQ_MAX_RETRIES`, plus a global deadline of
attempts × timeout checked between attempts) and never replay
business operations — only the LLM call itself is retried. The
synchronous SDK runs on FastAPI's threadpool for sync endpoints, so
the event loop is never blocked.

## Hybrid fusion (conservative)

Deterministic extraction always runs alongside Groq, then
`fuse_suggestions` merges without ever silently resolving conflicts:

- Category: Groq's if predicted, else deterministic's; a category
  disagreement is recorded in `disagreements` for human review.
- Fields: valid Groq values kept; missing fields are complemented
  from deterministic results only when they belong to the chosen
  category, pass `_check_field_type`, and have textual support.
- Same field, different values: Groq value kept, disagreement
  recorded (`{field, groq_value, deterministic_value}`) — never a
  silent overwrite in either direction.
- Per-field provenance is persisted in `suggestion_sources`
  (`groq` / `deterministic` / `agreement`); deterministic
  contributions are never reported as Groq-generated. Overall
  analysis `provider` stays honest (`groq` only when the LLM path
  produced the result set, `deterministic` on fallback).
- Evidence must support the **value**, not just exist: the cited
  excerpt must contain the value (normalized), its tokens, or its
  digits — decorative evidence for invented amounts is dropped.
- Stale protection: `apply-suggestion`/`reject-suggestion` accept an
  optional `expected_run_id` (409 on mismatch) and re-verify the run
  id immediately before writing. Residual race (a re-run landing
  between recheck and write) is documented, not eliminated, without
  transactional CAS on the analysis record.

## Privacy & security

- Document text is untrusted input: system prompt forbids obeying
  instructions inside the document; no tools/browsing/code execution.
- Prompts contain only: analysis instructions, active category
  metadata (names/field definitions), and the extracted document
  text (size-bounded). No JWTs, passwords, API keys or config.
- History events store provider/model/outcome/confidence/durations/
  token counts and decisions — never the key, raw prompts or full text.
- **External processing**: enabling Groq transmits extracted document
  text to Groq's API. That requires explicit operator enablement
  (`GROQ_ENABLED=true`) and should only be used where the data
  protection context allows it; live testing here used synthetic
  documents only.

## Human validation

Groq output is suggestions only. It never validates a document and
never overwrites user metadata silently: `apply-suggestion` keeps its
existing semantics (no overwrite by default, Sprint-3 revalidation),
now with optional `expected_run_id` stale protection (409);
`reject-suggestion` records an explicit human rejection;
corrections of suggested fields are traced as `human_decision=
"corrected"`. Definitive validation/lifecycle remains Member 2's.

## Traceability

`analysis_completed/failed` and `suggestion_applied/rejected` events
carry provider/model/outcome/confidence/suggestion id/human decision
through the existing append-only `HistoryService` (no duplicate
events; recovery/idempotence mechanisms unchanged).

## Benchmark (measured, synthetic)

`backend/scripts/benchmark_groq_vs_deterministic.py` — 3 labeled
synthetic cases, both pipelines, same categories:

| Case | Classification det./Groq | Fields F1 det./Groq | Groq latency/tokens |
|---|---|---|---|
| facture_simple | ✓ / ✓ | 1.000 / 1.000 | 1.66 s / 1994 |
| contrat_simple | ✓ / ✓ | 1.000 / 0.667 | 1.54 s / 2143 |
| livraison_simple | ✓ / ✓ | 1.000 / 0.667 | 1.19 s / 1869 |

Live smoke test (`tests/test_groq_live.py`, opt-in): correct category
and all expected fields on a synthetic invoice, 1726 tokens, 1.62 s.
**No accuracy superiority is claimed**: on these rule-aligned toy
cases the deterministic pipeline is perfect and faster; Groq's value
is semantic flexibility on messier real documents, to be measured on
authorized real samples before any such claim.

Expanded benchmark (22 cas : 11 dev + 11 held-out jamais utilisés
pour régler, ground truth complète, A=déterministe, B=Groq seul,
C=fusion hybride production ; held-out relancé avec espacement
après épuisement du quota gratuit — **0 erreur, 11/11 dispo**) :

Ground-truth held-out figé : `sha256[:16]=2cc741cfbadb9bdb` (toute
modification change cette empreinte — à consigner avant/après run).

| Jeu | Approche | Class. | Précision | Rappel | F1 | Halluc. | Manquants |
|---|---|---|---|---|---|---|---|
| DEV (n=11) | déterministe | 10/11 | 0.833 | 0.645 | 0.727 | 4 | 11 |
| DEV | Groq seul | 11/11 | 0.844 | 0.871 | 0.857 | 5 | 4 |
| DEV | **fusion** | **11/11** | 0.818 | 0.871 | **0.844** | 6 | 4 |
| HELDOUT (n=11) | déterministe | 8/11 | 0.833 | 0.536 | 0.652 | 3 | 13 |
| HELDOUT | Groq seul | **11/11** | 0.812 | 0.929 | **0.867** | 6 | 2 |
| HELDOUT | fusion | **11/11** | 0.788 | 0.929 | 0.852 | 7 | 2 |

**Comparabilité appariée** (documents où Groq a répondu) — les
trois lignes par jeu sont sur les *mêmes* documents, donc
comparables. **Disponibilité API** : 11/11 sur les deux jeux (0
`rate_limited` grâce à `--delay 8`, Retry-After honoré).
**Hybride bout-en-bout** (tous cas, fallback inclus) = fusion
appariée car disponibilité 100 % ici ; si Groq échoue, le fallback
déterministe prend le relais et les métriques bout-en-bout
réfléchissent ce mélange.

Lecture honnête : sur DEV, Groq seul (0.857) > fusion (0.844) par
précision ; sur HELDOUT, Groq seul (0.867) > fusion (0.852) — la
fusion n'est **pas supérieure** en extraction pure, mais elle est
la seule à rester complète quand Groq est indisponible (rate-limit,
timeout, clé manquante, provider désactivé), avec provenance par
champ (`suggestion_sources`), désaccords signalés (`disagreements`),
et jamais d'écrasement silencieux. Latence Groq moyenne ≈ 1.25 s/cas
(~2,000 tokens/cas), déterministe ≈ 0 ms. Le palier gratuit est
limité en tokens/minute : les salves sans espacement retombent en
`rate_limited` (fallback propre) ; le script accepte `--delay`.

## Limitations

- Structured-output strictness is enforced server-side post-hoc for
  category IDs (Groq anyOf+enum defect above); unknown IDs fall back.
- Confidence scores are uncalibrated model estimates.
- Input truncated at `GROQ_MAX_INPUT_CHARS` (marked in prompt);
  very long documents lose tail content for the LLM only
  (deterministic path still sees full text).
- Token usage is dominated by reasoning tokens on gpt-oss (~1.9k/case
  for short documents); cost/latency must be budgeted by operators.
- Live tests require a real key + network and are opt-in
  (`GROQ_LIVE_TEST=1`); without them they skip, never fake-pass.
- **Stale-suggestion protection** : réservation atomique (CAS
  `claim_run` + `update_if_run` gardée par `last_analysis_run_id`) +
  libération de la réservation si l'application échoue (`release_claim`).
  Fenêtre résiduelle documentée : si une nouvelle analyse supersède entre
  `claim_run` (qui réussit) et `update_if_run` (qui échoue car
  `last_analysis_run_id` a changé), l'application échoue proprement (409)
  et la réservation est nettoyée — pas de blocage permanent. Sans CAS
  transactionnel Mongo, la fenêtre ms entre réservation et écriture
  gardée reste théorique.
- **Budget temps global** : timeout par requête = budget restant
  (`attempts × timeout`), appliqué *pendant* chaque appel SDK
  (`timeout=remaining`), plus pause `Retry-After` serveur honorée
  entre tentatives (plafonnée au budget restant). Le timeout est
  **strict** : le SDK sous-jacent (httpx) respecte ce délai incluant
  ses propres réessais internes ; le budget global n'est jamais
  dépassé.
- Pas de clé d'idempotence côté upload (préexistant).
- **Métrique d'hallucination** : `hallucinated = FP` compte toute valeur
  prédite absente du ground truth de référence. Sur données synthétiques,
  le ground truth est complet par construction ; sur données réelles,
  des valeurs **correctes mais non annotées** (ex: `partie`, `client`
  extraits du texte mais absents de la référence) seraient comptées comme
  FP → hallucinations. Les tableaux ci-dessus conservent la définition
  brute ; l'interprétation sur données réelles requiert un ground truth
  exhaustif ou une revue humaine des FP.
- **Rotation de clé API** : la clé Groq utilisée pour les tests en direct
  est stockée dans l'environnement utilisateur local (jamais committée,
  jamais imprimée). **Action utilisateur requise** : révoquer et régénérer
  la clé via la console Groq avant toute mise en production.
