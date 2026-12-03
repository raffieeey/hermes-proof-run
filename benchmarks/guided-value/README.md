# Guided-value: fulfilment-desk benchmark

This directory measures one product claim: a procedure demonstrated once by a
stronger teacher lets a cheaper follower complete a multi-step fulfilment task
more often than the same follower working without the procedure. It is a
synthetic, matched-instance benchmark. It does not touch a real inventory,
supplier or customer, and it is not a general model-quality comparison.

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
tool-boundary gate. This is the regime where a saved procedure should matter.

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

## Result

The retained result for the full run is in
[`results-2026-12-03.json`](results-2026-12-03.json). It uses the `commandcode`
route with `gpt-6-luna` teaching and
`deepseek/deepseek-v4.1-flash-fast` following, five matched instances per arm
per task. The exact pass counts, interval, per-task breakdown, token use, gate
blocks, teaching attempts and raw traces are in that record. The headline is
also summarized in the repository README after the run is reviewed.

## Fairness and limits

Controlled: model, tools, tool descriptions, system prompt, task text, matched
instance per run index, arm order alternation, one run at a time, and the
per-task API-call budget. The guided arm additionally gets the captured
procedure, its guide and its gate. No follower run is retried. The teacher
alone gets the policy note.

Not controlled or not claimed:

- The teacher sees the policy and the unguided follower does not. The comparison
  measures a taught procedure plus gate against no supplied policy, not against
  the same rules written into the follower prompt. A policy-text-only arm is
  still the missing control for separating "any procedural text" from
  "demonstrated and gated procedure".
- The task instances are synthetic variants in one domain. Runs cluster by
  template, so the simple Wilson/Newcombe intervals in the record treat
  observations as independent and understate uncertainty over new tasks. Read
  the per-task matched view and a task-cluster bootstrap alongside the pooled
  interval.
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
