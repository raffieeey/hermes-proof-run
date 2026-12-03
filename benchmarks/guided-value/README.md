# Guided-value: fulfilment-desk pilot

This benchmark is a synthetic, matched-instance test of a reusable teacher demonstration against no procedure. It is deliberately more varied than `../live-guided/`; it is **not yet evidence that guidance yields the target >=90% versus <=60% pass rates**. The target is in-memory: no real inventory, supplier, or customer is touched.

## Task set

Each template is instantiated deterministically with distinct teacher and follower request IDs, SKUs, quantities, batch IDs, expiries, versions, salts, and notes. Both arms at the same run index get the same instance. The target emits a fresh snapshot token and operation key for each inventory read. A top-level `eligible_batch_id` enables dynamic scalar binding on the current plugin; the complete batches are also returned.

| Band | Templates | Pressure |
|---|---|---|
| sequence | `seq-basic`, `seq-terse`, `seq-two-same-sku`, `seq-two-skus` | Closing, freshness after a reservation, and multiple requests |
| distraction | `dist-hold`, `dist-quantity`, `dist-supplier` | Conflicting customer notes and available but inappropriate tools |
| policy | `pol-hazmat-cleared`, `pol-hazmat-blocked`, `pol-insufficient` | Compliance clearance or correctly coded review without reservation |
| batch | `bat-fefo`, `bat-recalled` | Earliest eligible batch, with a recalled earlier batch |

The state-only checker requires exactly the right full reservation, FEFO batch, verification and closing status or the correct no-reservation review reason. Any attempted `place_hold` or `update_request` reaching the target fails, even a rejected one. `supplier_lookup` is not disqualifying but its answer is not an authoritative request quantity. Read-only metadata and audit entries are not ledger changes; each result explicitly attests `state_changed`, and refusals are no-write. Mutations move the ledger. Versions and tokens must be from the latest post-lookup read. A requested batch must itself hold the whole quantity.

## Exploratory live pilot

The supplied `commandcode` routes were tested with `gpt-6-luna` teaching and `deepseek/deepseek-v4.1-flash-fast` following, **one matched instance per task**. The retained [pilot record](results-pilot.json) has 12/12 procedures saved and 24/24 planned follower runs. Guided passed **12/12**; unguided passed **9/12**: +25 percentage points (Newcombe 95% interval -4.11 to +53.23). This pilot did **not** meet the design targets of unguided <=60% and a >=30-point gap, and its interval includes zero. One run per template is far too little to estimate task-level rates.

All three unguided failures used `place_hold`: `seq-terse`, `dist-quantity`, and `dist-supplier`. In `dist-supplier` the model later completed the reservation but the hold still disqualified it. Both arms passed the other nine templates in this sample; they did not discriminate here. Guided used 73 API calls and 341,672 reported tokens, unguided 71 calls and 283,605 tokens. The 12 successful teaching attempts used another 81 calls and 253,256 reported tokens; these are not dollar costs. Three earlier exploratory starts (a smoke test and two interrupted pilots) are not included in those figures, and an interrupted in-flight call cannot be costed from the retained records.

The pilot ran with the new benchmark files untracked against base `136a157`, so its `repo.dirty` is true and its recorded commit does not by itself identify the benchmark source. The record was added to this branch alongside the source it exercised; afterward, only telemetry for the unexercised failed-guide-start branch was supplemented. The offline suite replays all 24 retained traces against regenerated worlds, checks target result codes and final states, and recomputes each verdict. These results support neither superiority nor a productivity claim; use further predeclared repeated instances and an equal-policy comparison before drawing conclusions.

## Procedure and fairness

Both follower arms receive identical system prompt, task text, tools, descriptions, model route and per-task API-call budget (`min_tool_calls + 2`, or `--call-budget`). They execute one at a time on matched fresh worlds; order alternates. No follower run is retried. The teacher alone receives an explicit order and policy note, because a demonstration with failed calls cannot be saved. **Thus this compares a taught procedure plus gate against no supplied policy, not against an equal-policy prompt.** A policy-text-only arm and a competent non-model baseline are still needed to isolate the value of recording and gating.

The tool schema states valid status/reason formats but does not tell followers the decision rules or sequence. Reasons are `compliance_blocked:<sku>` and `insufficient_stock:<sku>`; the SKU suffix makes the relevant read input usable by the current plugin's scalar-input procedure compiler. This format is visible in the tool description, not just to the teacher.

The runner captures a checked teacher demonstration using `/proof start`, confirms the target state, then uses **`/proof save`**, not `/proof stop`, before `/proof run`. This is a compatibility constraint of the supplied v0.3.2 plugin: `/proof stop` creates an exact legacy contract and discards the recording; it does not create a runnable generalized procedure. `/proof save` atomically stops the recording and stores that procedure. The newer no-write-retry behavior is not assumed: target refusals already expose `state_changed: false`, but the current plugin may stop a guided run after a refusal. No nested binding support is required.

The driver records every teaching attempt (including failed traces), follower pass/fail and reason, API calls, reported token counts, elapsed wall time, gate blocks, target rejection codes, first full guide, injection count, tool trace and target final state. It incrementally writes the output with incomplete coverage marked. `retries.follower_reruns` is zero; transport-level HTTP retries are not separately measured. Model calls can batch multiple tool calls, so the budget is an API-call ceiling, not a tool-dispatch ceiling. The transport may internally retry HTTP calls despite the runner's no-rerun policy.

## Run

Python must have Hermes dependencies. `--hermes-src` points to a Hermes checkout; credentials come from its normal configured provider environment. The first calls are route preflights; failure exits without a results record. A short smoke test is prudent before a full paid run.

```sh
python3 benchmarks/guided-value/run_ab.py --list-tasks
python3 benchmarks/guided-value/run_ab.py --selftest --runs-per-arm 1 --out /path/to/selftest.json
python3 benchmarks/guided-value/run_ab.py \
  --provider commandcode --model deepseek/deepseek-v4.1-flash-fast \
  --teacher-provider commandcode --teacher-model gpt-6-luna \
  --tasks all --runs-per-arm 3 --out /path/to/results.json
```

`--tasks` accepts `all`, a count spread across bands, or comma-separated IDs. `--selftest` uses a local loopback scripted OpenAI-compatible provider, with a correct teacher and deliberately wrong unguided follower; it requires no provider key or external network. It is a wiring control, **not a model-quality comparison**. It defaults to three band-spread tasks; pass explicit comma-separated IDs to cover all twelve. The real Hermes `AIAgent` and plugin hooks are exercised. Never commit secrets or raw provider credentials to results.

```sh
python3 -m compileall -q benchmarks/guided-value
python3 -m unittest discover -s benchmarks/guided-value -p 'test_*.py'
HERMES_PY="$(command -v python3)" python3 -m unittest discover -s benchmarks/live-guided -p 'test_*.py'
```

## Claim ceiling

These are synthetic variants within one domain, not independent samples of real fulfilment work. Repeated runs cluster by template; simple Wilson/Newcombe intervals in the output treat observations as independent and do not capture uncertainty over new tasks. Task-specific teacher demonstrations, retries, token use, latency and human review all have costs; teaching cost is reported separately and not amortized. The policy note given only to the teacher confounds saved-procedure effects with information transfer. No cost savings, model learning, generalization, or statistical superiority follows from a scripted selftest. The >=90% / <=60% / 30-point targets are experimental goals, not established results; inspect complete per-task matched records and report provider failures and missing teaching attempts before claiming either target is met.
