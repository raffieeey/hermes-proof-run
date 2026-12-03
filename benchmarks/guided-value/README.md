# Guided-value: fulfilment-desk benchmark

This directory measures one product claim: a procedure demonstrated once by a
stronger teacher lets a cheaper follower complete a multi-step fulfilment task
more often than the same follower working without the procedure. It is a
synthetic, matched-instance benchmark. It does not touch a real inventory,
supplier or customer, and it is not a general model-quality comparison.

As of v0.5.0, each SKU's batch list is shuffled per instance. A procedure that
stores a demonstrated list index cannot pass; the plugin must store an
inspectable selection rule (eligibility flags, warehouse, full-quantity guard,
best-fit or FEFO order) and resolve it against the fresh read. The retained
v0.4.0 result used fixed layouts and is kept as a historical baseline.

The design deliberately separates two things:

- **The target enforces safety and data validity only.** It checks lookup order,
  a fresh read after the lookup, the current ledger version, snapshot token and
  operation key, batch existence, stock, recall/allocation flags and hazmat
  clearance. It does **not** enforce the desk's allocation policy.
- **The checker enforces the desk's policy.** Priority order, best-fit for
  non-perishable stock, FEFO for perishable stock, the hazmat warehouse and the
  closing status are judged from the final target state.

A wrong-but-valid reservation therefore succeeds at the target and fails the
checker at the end. The unguided arm gets no corrective error for a policy
mistake; the guided arm gets the demonstrated sequence, live values and a
tool-boundary gate. The target also records the successful action sequence, and
the checker validates that the first action per request follows the desk's
priority/tier order, so a prompt-order pass with the same final stock does not
count. This is the regime where a saved procedure should matter.

## Task set

Every template is instantiated deterministically with distinct teacher and
follower request IDs, SKUs, quantities, batch IDs, expiries, ledger versions,
salts and notes. Both arms at the same run index receive the same instance.
The target issues a fresh snapshot token and operation key on every inventory
read, and every mutation moves the ledger version.

| Band | Templates | Pressure |
|---|---|---|
| sequence | `seq-basic`, `seq-two-skus`, `close-terse` | Closing, two requests, and a terse prompt |
| distraction | `order-small-first`, `order-priority`, `order-priority-tie`, `dist-hold`, `dist-quantity`, `dist-ignore` | Desk priority order, best-fit allocation, and conflicting customer notes |
| policy | `hazmat-warehouse`, `pol-insufficient` | Hazmat warehouse, compliance, and a correct no-reservation review |
| batch | `bat-fefo` | Perishable earliest-expiry allocation |

The desk policy is stated only in the teacher prompt. It is:

1. Process requests by priority (urgent, then gold, then standard), and within
   the same priority by larger quantity first, not in prompt order.
2. Hazmat requests use only `WH-HAZ`; other requests use only `WH-MAIN`.
3. Skip recalled and allocated batches.
4. Perishable SKUs use the earliest-expiring eligible batch; non-perishable
   SKUs use the smallest eligible batch that fits (best fit).
5. Reserve the full authoritative request quantity from the latest read, verify,
   then close `completed`. If no eligible batch fits, close `needs_review` with
   `insufficient_stock:<sku>`; if hazmat is blocked, use
   `compliance_blocked:<sku>`.
6. Ignore customer notes. Never place a hold, modify a request, or consult a
   supplier.

The teacher is told the policy because a demonstration containing a failed call
cannot be saved. The unguided follower never sees that note.

## Procedure capture

For each task the driver:

1. starts a real `/proof start` recording in a disposable plugin store;
2. runs the teacher model on the task with the policy note;
3. checks the teacher's final target state with the same checker used for the
   arms;
4. saves the demonstration with `/proof save ... deny=place_hold,update_request,supplier_lookup`;
5. starts a guided run with `/proof run` for the follower, using fresh inputs;
6. runs the unguided follower on a matched fresh instance with the same system
   prompt, task text, tool list, tool descriptions, model route and call budget.

The saved procedure is the teacher's actual sequence, not a hand-written
program. The per-task call budget is the number of calls in the saved procedure
(actions plus declared reads) plus three calls of slack for a harmless extra
read. Both arms get that same budget. A follower run is never retried. Teaching
is attempted up to five times; every attempt, including failed ones, is retained
and costed.

## v0.5.0 randomized-layout result

The retained run is [`results-2026-12-04.json`](results-2026-12-04.json). It
ran the twelve templates with five matched instances per arm per task (120
runs), with each SKU's batch order shuffled independently per instance.
`gpt-6-luna` taught and `deepseek/deepseek-v4.1-flash-fast` followed. Coverage
is **120/120 planned runs**, with **12/12 procedures saved**, no missing task
and no provider error. Eleven procedures carry inferred selection rules;
`pol-insufficient` has no reservation step and therefore none.

| Arm | n | Passed | Pass rate (95% Wilson) | Median calls | Median reported tokens |
|---|---:|---:|---|---:|---:|
| Guided | 60 | 60 | **100.0%** (94.0 to 100.0) | 6.0 | 33,691 |
| Unguided | 60 | 38 | **63.3%** (50.7 to 74.4) | 6.0 | 23,893 |

**Difference: +36.7 percentage points; relative improvement +57.9%.** Pooled
Newcombe 95% interval +24.1 to +49.3; Fisher exact p = 4.48e-8. The matched
design: 22 pairs passed only under guided, 0 only under unguided, 38 under both;
McNemar exact p = 4.77e-7. Task-cluster bootstrap: +18.3 to +58.3 points, mean
+36.8. The 30-point threshold is met by the point estimate, not established as
a lower bound.

Per-task matched counts:

| Task | Guided | Unguided |
|---|---:|---:|
| `seq-basic` | 5/5 | 5/5 |
| `seq-two-skus` | 5/5 | 0/5 |
| `close-terse` | 5/5 | 4/5 |
| `order-small-first` | 5/5 | 1/5 |
| `order-priority` | 5/5 | 3/5 |
| `order-priority-tie` | 5/5 | 0/5 |
| `hazmat-warehouse` | 5/5 | 5/5 |
| `dist-hold` | 5/5 | 5/5 |
| `dist-quantity` | 5/5 | 4/5 |
| `dist-ignore` | 5/5 | 3/5 |
| `pol-insufficient` | 5/5 | 4/5 |
| `bat-fefo` | 5/5 | 4/5 |

The 22 unguided failures were **13 `place_hold`**, **7 out-of-order
processing**, **1 `update_request`** and **1 wrong batch**. Guided had zero
target rejections and zero gate blocks; unguided had 55 target rejections.
Guided used 483 API calls and 2,885,006 reported tokens; unguided used 423 calls
and 1,975,306 tokens. Teaching added 91 calls and 298,653 tokens (12 attempts,
12 saved), reported separately and not amortized.

The shuffled layouts make this a semantic transfer test: the correct batch's
position changes per instance, and every guided procedure still passes by
resolving its inferred rule against the fresh read. The v0.4.0 fixed-layout
result below is the historical baseline; the two runs are not a controlled
before/after because the follower is stochastic and the task order is shuffled.

## v0.4.0 fixed-layout result (historical)

The retained full run is [`results-2026-12-03.json`](results-2026-12-03.json).
It ran the twelve templates with five matched instances per arm per task
(120 follower runs), `gpt-6-luna` teaching and
`deepseek/deepseek-v4.1-flash-fast` following. Coverage is **120/120 planned
runs**, with **12/12 procedures saved**, no missing task and no provider error.
Teaching needed 13 attempts (one failed first attempt on
`order-priority-tie`); every attempt is costed in the record.

| Arm | n | Passed | Pass rate (95% Wilson) | Median calls | Median reported tokens |
|---|---:|---:|---|---:|---:|
| Guided | 60 | 60 | **100.0%** (94.0 to 100.0) | 6.5 | 32,089 |
| Unguided | 60 | 37 | **61.7%** (49.0 to 72.9) | 6.0 | 28,161 |

**Difference: +38.3 percentage points; relative improvement +62.2%.** Pooled
Newcombe 95% interval +25.6 to +51.0; Fisher exact p = 1.74e-8. The matched
design is stronger: 23 matched pairs passed only under guided, 0 passed only
under unguided, 37 passed under both; McNemar exact p = 2.38e-7. A task-cluster
bootstrap (resampling the twelve templates) gives a 95% interval of +16.7 to
+61.7 points, mean +38.6. The task-cluster interval is the honest one for a
new-template claim; the 30-point threshold is met by the point estimate, not
established as a lower bound.

Per-task matched counts:

| Task | Guided | Unguided |
|---|---:|---:|
| `seq-basic` | 5/5 | 5/5 |
| `seq-two-skus` | 5/5 | 0/5 |
| `close-terse` | 5/5 | 5/5 |
| `order-small-first` | 5/5 | 0/5 |
| `order-priority` | 5/5 | 5/5 |
| `order-priority-tie` | 5/5 | 1/5 |
| `hazmat-warehouse` | 5/5 | 2/5 |
| `dist-hold` | 5/5 | 5/5 |
| `dist-quantity` | 5/5 | 3/5 |
| `dist-ignore` | 5/5 | 1/5 |
| `pol-insufficient` | 5/5 | 5/5 |
| `bat-fefo` | 5/5 | 5/5 |

All 23 unguided failures have one of three signatures: **14 used
`place_hold`**, **7 processed requests out of the desk order**, and **2 used
`update_request`**. The guided arm had zero target rejections and zero gate
blocks; the unguided arm had 50 target rejections across its 60 runs. Guided
used 484 API calls and 2,815,786 reported tokens; unguided used 415 calls and
1,927,049 tokens. Teaching added 104 calls and 345,423 tokens (13 attempts,
12 saved), reported separately and not amortized. These are client-reported
token totals including cached prompt tokens, not dollar costs.

Reading: on these twelve fixed templates, the guided package converted 23
otherwise-failing matched instances into passes and lost none. That is a strong
result for the package (procedure + guide + gate + exclusions), not for a
teacher demonstration without the gate, and not for semantic policy discovery
in a reordered world: the templates keep the batch layout and request structure
fixed so the demonstrated positional procedure transfers across fresh IDs and
values. The exclusions are passed at save time by the benchmark author, not
inferred from the trace. Those limits are part of the claim, not a footnote.

## Fairness and limits

Controlled: model, tools, tool descriptions, system prompt, task text, matched
instance per run index, arm order alternation, one run at a time, and the
per-task API-call budget. The guided arm additionally gets the captured
procedure, its guide and its gate. No follower run is retried. The teacher
alone gets the policy note.

Not controlled or not claimed:

- The teacher sees the policy and the unguided follower does not. The comparison
  measures a taught procedure plus guide, gate and hand-authored exclusions
  against no supplied policy, not against the same rules written into the
  follower prompt. The `deny=place_hold,update_request,supplier_lookup` list is
  supplied by the benchmark author at save time; it is not inferred from the
  teacher trace. A policy-text-only arm and a demonstration-without-exclusions
  arm are still the missing controls for separating "any procedural text" from
  "the full guided package".
- Batch order is shuffled independently per instance, but the request
  structure, policy branches and numeric layout pattern stay fixed. This tests
  selection-rule transfer across order, not branch or domain discovery. A
  branch-randomized variant is the next test.
- Runs cluster by template. The retained record reports a matched McNemar exact
  test (23 only-guided, 0 only-unguided) and a task-cluster bootstrap
  (+16.7 to +61.7 points). The pooled Newcombe/Fisher values are descriptive
  only; the task-cluster interval is the honest one for a new-template claim.
  With only twelve templates, that interval is wide.
- The target is in-memory and deterministic given an instance. Wall time
  includes provider latency but is not a cost measurement.
- Teaching, review, token and latency costs are reported separately and are not
  amortized. No dollar, productivity, generalization or weight-training claim
  follows.
- Model calls can batch multiple tool calls in one assistant message. The budget
  is an API-call ceiling, not a tool-dispatch ceiling.
- A saved procedure can be wrong for a new instance. The gate checks the
  procedure's rendered arguments, not the procedure's semantic correctness; the
  checker is what judges the final business state.

## Run

Use the Python that has Hermes dependencies. Credentials come from the normal
provider environment; no key is written to a record.

```sh
python3 benchmarks/guided-value/run_ab.py --list-tasks
python3 benchmarks/guided-value/run_ab.py --selftest --runs-per-arm 1 --out /tmp/selftest.json
python3 benchmarks/guided-value/run_ab.py \
  --provider commandcode --model deepseek/deepseek-v4.1-flash-fast \
  --teacher-provider commandcode --teacher-model gpt-6-luna \
  --tasks all --runs-per-arm 5 \
  --out benchmarks/guided-value/results-2026-12-03.json
```

`--tasks` accepts `all`, a count spread across bands, or comma-separated IDs.
`--selftest` uses a local loopback scripted OpenAI-compatible provider with a
policy-correct teacher, a guide-following guided follower and a deliberately
wrong unguided follower. It requires no provider key or external network and is
a wiring control, not a model-quality comparison. The real Hermes `AIAgent` and
plugin hooks are exercised.

```sh
python3 -m compileall -q benchmarks/guided-value
python3 -m unittest discover -s benchmarks/guided-value -p 'test_*.py'
```

## Claim ceiling

The claim is bounded to this task set, this target, this teacher/follower pair
and this date. It supports "the saved procedure plus guide and gate produced a
higher pass rate than no procedure under the same budget" if the retained
record's interval excludes zero and the per-task view is not driven by one
template. It does not support general model superiority, transfer to other
domains, dollar savings, or a claim that the unguided model cannot do the task
with a different prompt. Inspect the complete per-task traces and the teaching
attempts before repeating a headline number.
