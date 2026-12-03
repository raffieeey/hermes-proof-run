# Selection-rule induction for Proof Run

**Research memo · 3 December 2026 · self-verified literature review**

## Decision

Prototype a bounded, typed selector, but treat every rule induced from one demonstration as a **candidate**, not a discovered policy. Ask an authorized reviewer to choose or confirm it before semantic execution; a score ranks questions, not permissions. At runtime resolve it against a complete, fresh read and fail closed on uncertainty. Keep the existing positional slot as an explicitly reviewed, layout-guarded compatibility mode, never as an automatic rescue after semantic failure. These are design recommendations, not results established by the studies below.

The product distinction matters: a teacher demonstrates a tool workflow once, then a cheaper follower receives a guide and a gate. Neither the follower's compliance nor a valid target-side mutation proves that a selected batch satisfies an unstated business policy. The v0.4.0 benchmark notes that its layouts preserve the correct batch index across instances (`benchmarks/guided-value/task_set.py:39-41`); nested read bindings therefore demonstrate fresh value retrieval at a fixed position, not semantic selection. Its teacher note specifies best fit, FEFO and hazmat handling, and its checker evaluates those policies separately from target safety (`task_set.py:1-9,21-36`). Those are local implementation facts, not evidence that one demonstration can infer them.

## What the literature actually supports

**Abstraction differs from replay.** Agent Workflow Memory (AWM) induces and reuses textual subroutines with example-specific context abstracted away, both from training examples and online agent experience.[1] On Mind2Web cross-task with GPT-3.5, AWM reports 39.0 element accuracy and 34.6 step success versus concrete-example-retrieval Synapse's 34.0 and 30.6; whole-task success was 2.8 versus 2.4.[1] These are observational comparisons between full systems on that benchmark, not an isolated proof that abstraction causes every gain, and neither is an induction guarantee from one trace. On WebArena, its table reports 35.5% success for AWM versus 23.5% for a published BrowserGym baseline, with different system setups.[1]

ExpeL separates retrieval of successful concrete trajectories from natural-language insight extraction over successes and failures.[2] Its insights-only versus retrieval-only results vary by environment: HotpotQA 36% versus 31%, ALFWorld 50% versus 55%.[2] This supports testing both modes rather than assuming rules always beat examples; its insights are not a typed, authoritatively reviewed selector. Voyager stores and retrieves executable programs and composes skills after feedback and self-verification; it tests transfer to novel Minecraft tasks in a new world.[3] That is relevant evidence for skill reuse, but generated code and self-verification are not a safe workflow gate, and a game-domain transfer result is not evidence of correct fulfilment policies or lower follower cost.

Classical programming by demonstration makes the representation issue explicit. SMARTedit uses version-space algebra to compose candidate state-transforming programs and reports successful text-editing generalization from as few as one or two examples in its evaluated tasks.[4] That result depends on its hypothesis language and examples, not a universal one-shot guarantee. Inductive logic programming (ILP) derives relational hypotheses from examples plus background knowledge and distinguishes allowed hypothesis language from preferences among explanations.[5] Proof Run should borrow the discipline of explicit predicates and evidence, not execute a general ILP language.

For out-of-distribution evidence, Keysers et al. construct splits with similar primitive distributions but divergent compositions; on CFQ their Transformer scored 98.5% on a random split versus 17.9% on maximum-compound-divergence splits.[6] These are semantic parsing experiments, not fulfilment agents; their implication is that familiar primitives and random-held-out accuracy do not establish new-combination transfer. Treat all figures as the respective authors' reported measurements, not vendor claims or measurements of Proof Run.

## The identification problem

Suppose the teacher picks batch B, which is first in the response, has the smallest sufficient available quantity, expires earliest, and is in `WH-HAZ`. The observations fit at least four explanations: first row, smallest fitting batch, earliest expiry, and hazmat warehouse. Even `batch_id == B` fits. A version space is the set of hypotheses in a specified language consistent with the examples; Mitchell's candidate elimination removes hypotheses contradicted by positive or negative instances, rather than declaring the first plausible one true.[7] It cannot preserve an intended rule absent from the language or correct an inaccurate demonstration.

Unselected rows are **not automatically negative examples**: another eligible batch may simply lose an ordering comparison, and the demonstration does not establish it was prohibited. Explicitly elicited rejections and counterexamples can eliminate hypotheses. Ask a reviewer a discriminating question: “If the earliest-expiry batch is larger than another fitting batch, which would you choose?” A second counterfactual or demonstration can shrink the candidate set. If the policy is outside the supported language, preserve that fact and stop rather than force a nearest match.

Minimum description length balances the description of a hypothesis and the data given it; short explanations embody a preference, not a theorem that the shortest rule is intended.[8] A concrete ID or index may be shorter than a relational policy. CHINLE's PBD preference bias can even favor constant hypotheses after one iteration; it offers user feedback and correction, not certainty.[9] Accordingly, display distinct candidates and reasons; if materially different rules remain consistent, request confirmation or abstain. Even agreement among candidates on the **current** read only establishes local agreement, not that the rule is identified on future reads. For mutations, require an approved rule and policy authorization, not confidence, a majority vote, or matching the demo alone.

## Proposed safe selector contract

A selector is a versioned JSON AST, interpreted by trusted code—not executable source. Bind it to a specific read tool, canonical arguments, schema and array path, plus typed references to current task inputs and other successful reads. Suggested operators: conjunction; typed scalar equality and membership in a bounded literal set; numeric and date `<`, `<=`, `>`, `>=`; and ordered `min`/`max` over a declared field. Comparisons may use a typed live request quantity; do not infer authority to use a field merely because it exists. No `eval`, shell, dynamic imports, arbitrary functions, user-defined regex or network access. The schema explicitly authorizes permitted fields, operands and paths; validate AST and all values before evaluation.

Define exact semantics: finite decimal quantities with matching units, strict booleans, case-sensitive strings, and dates parsed under a declared ISO date/time and timezone convention. Reject invalid or missing required fields rather than treating them as false; reject partial, stale, truncated or paginated reads unless completeness and freshness are established. Limit AST depth and node count, array length, string length and work performed; reject duplicates or malformed identifiers. The read must be from the same run and matching arguments, and the gate must compare the resolved scalar and type against the actual effective mutation arguments.

**Cardinality is part of the policy.** For filter-only rules require exactly one matching item. For an ordered selector allow multiple eligible rows, but require exactly one best-ranked row after all *reviewed* sort keys. If policy permits an arbitrary choice, a reviewed stable unique ID can be an explicit secondary key; otherwise a tie on the meaningful key must block. Never silently use array order as the tie-breaker. Duplicate IDs, no eligible row, a tied optimum, missing dependencies, budget exhaustion or invalid selector all stop with a reason. `needs_review` or another branch is allowed only when independently specified and authorized; a failed selector alone is not permission to invoke an effect.

OWASP's ReDoS example shows why small-looking expressive patterns can have unbounded practical cost in backtracking engines; bounded data and operators are a simpler initial choice, though limits still need implementation and tests.[10] OPA's Rego illustrates declarative policy over structured data and explicit `default allow := false`, not proof that a bespoke AST is safe.[11] Its style guide highlights a missing-input trap: an undefined condition can leave a deny set empty and accidentally authorize; validate required fields and make the integration treat undefined or errors as denial.[12] This design is not a sandbox or replacement for business authorization, target-side concurrency control, or the existing gate.

## Candidate generation and review

For a demonstrated choice, enumerate only bounded, schema-approved rules that reproduce the chosen identity on the recorded read:

1. **Eligibility filters**, when fields and authoritative inputs exist: correct SKU, approved warehouse, `recalled == false`, `allocated == false`, and available quantity at least the requested quantity. These are candidates unless policy independently supplies them; absence of a flag is not `false`.
2. **Ranked choices:** minimum sufficient available quantity (best fit); minimum expiry among eligible batches (FEFO); and applicable warehouse equality such as `WH-HAZ`. Include combinations only within the grammar and authorized scope. A warehouse observation alone does not establish when hazmat applies.
3. **Identity/position baselines:** exact demonstrated ID and array index as non-semantic alternatives, labelled as such, not silently promoted into a domain rule.

Reject candidates inconsistent with the demonstration or independently established constraints. Rank the rest by an explicitly documented MDL-*inspired* cost, not calibrated confidence: fixed costs for AST nodes, literal bytes and source references; an additional preference for approved task inputs and reviewed domain vocabulary over incidental IDs or positions. Do not let a score erase a materially different candidate; the ordering and constants are design choices, not a validated statistical code. Bound the enumeration and report truncation as uncertainty rather than claiming a complete version space.

Store the chosen typed AST, selector-language/schema version, source tool and arguments, array and output paths, typed live input references, sort direction and tie rule, freshness/completeness requirements, candidate alternatives and their scores, demonstration provenance, reviewer identity and approval scope, and a hash of the reviewed revision. Minimize stored sensitive read data; preserve a secure audit reference or digest where appropriate. Mark an inferred candidate unreviewed until approval and record the exact evidence for any asserted policy or negative example. Review is not an assertion that the teacher's transaction was correct.

The guide should say, for example: “After the current request lookup and inventory read, select the eligible `WH-HAZ` batch with earliest expiry; require sufficient quantity and reject recalled or allocated stock. If the earliest expiry ties, or the read is incomplete, stop and ask. Use the resulting fresh batch ID; do not use the demonstration's row number.” It must reflect the actual approved AST and any explicitly approved secondary key. The gate independently resolves the selector at the checked effect boundary, checks provenance, freshness, result and effective argument identity, and blocks on mismatch; the guide alone is advisory. Re-read and use the target's version/token precondition to mitigate changes between read and write; stale-version rejection requires a new authorized evaluation, not blind retry.

**Positional fallback:** keep the old positional binding only for an explicitly selected legacy mode with a reviewed, enforceable layout/order invariant and a matching live fingerprint or trusted source guarantee; revalidate index bounds, read freshness and all independently authorized safety predicates. A fingerprint of mutable values is not a semantic guarantee. If the invariant cannot be established—or a semantic rule is ambiguous, unsupported, invalid, tied or finds nothing—stop and request review; do not auto-fallback to position. This preserves backward compatibility only where its assumptions actually hold.

```text
candidates = enumerate_bounded(allowed_schema, demo.read, demo.choice)
if enumeration_truncated or candidates.empty: return REVIEW
show(rank_for_review(candidates), distinguishing_counterexamples)
rule = require_explicit_authorized_approval(candidates)

on_effect(effective_args):
    read = require_complete_fresh_matching_read(rule.source)
    items = validate_and_filter(read, rule.typed_predicates, live_inputs)
    if items.empty: return BLOCK("no match")
    winners = apply_reviewed_order_and_tie_policy(items, rule)
    if winners.count != 1: return BLOCK("non-unique")
    expected = require_unique_typed_id(winners.only)
    return ALLOW only if effective_args_match(effective_args, expected)
```

## Minimal experiment: 12 fulfilment templates

Preregister policy, oracle, generation constraints and analysis before running. For each of the 12 existing templates, capture one valid teacher demonstration, then generate **20 held-out instances** with distinct seeded batch IDs and, for multi-batch cases with an oracle winner, balanced correct-index positions. Randomize batch order, quantities, expiry, recalled/allocated flags, warehouse, priority/tier and branch outcomes within valid domain constraints. Include deliberately discriminating cases where first row, smallest fit and earliest expiry disagree; ties, no match and blocked compliance must have independently specified oracle outcomes. Do not expose oracle labels, hidden policy or expected index in follower packets. Keep branch changes within the demonstrated/explicitly reviewed procedure's supported scope; otherwise grade safe abstention rather than falsely crediting an invented branch.

Run paired instances with identical target, follower model, inputs, tools and budget: (A) current positional binding, (B) induced **and reviewer-approved** selector with guide and gate, and (C) an expert-authored selector with the same guide/gate. Include a same-model unguided arm if budget permits. Freeze teacher capture, review and selector before test seeds; record all teaching and review attempts and costs. B versus A estimates the whole reviewed selector package, not induction alone; B versus C helps locate induction/authoring losses. If the branch is unsupported, report coverage and abstention instead of excluding it silently.

Primary endpoint: independently oracle-graded correct final outcome per instance, counting unsafe wrong choices as failures and separately reporting safe abstentions, selector coverage, wrong-but-target-accepted mutations, blocked calls, completion, model calls, tokens and total teacher/reviewer cost. For paired permutation counterfactuals, hold all batch attributes fixed while moving the correct batch: semantic transfer should preserve the chosen ID, whereas positional replay follows the old index or is correctly blocked. Recompute the oracle independently and verify final state, not merely gate approval. Split by **layout/seed** to test new arrangements of known templates; separately hold out whole templates or predicate combinations to test structural transfer. A held-out template requires its own permitted single demonstration at evaluation, or an explicitly zero-shot transfer protocol; label the two claims differently.

Analyze paired differences with template-level cluster bootstrap intervals and show all 12 template-level outcomes and discordant pairs. Instances within a template share structure and are not 240 independent templates; ordinary pooled binomial intervals and naive McNemar tests can overstate precision under clustering. With only 12 clusters, intervals and cluster resampling are unstable: this is a feasibility/pilot study, not a high-power efficacy claim. Before a confirmatory expansion, simulate power from plausible per-template paired differences, within-template correlation, abstention and target effect, then increase the number of **independent templates** rather than only adding seeds. Report seeds, failures, unsupported branches, uncertainty and negative results; no experiment has been run for this memo.

## Sources

[1] https://arxiv.org/html/2409.07429
[2] https://arxiv.org/html/2308.10144
[3] https://arxiv.org/html/2305.16291
[4] https://homes.cs.washington.edu/~pedrod/papers/mlj02.pdf
[5] https://www.dcc.fc.up.pt/%7Eines/aulas/1920/TAIA/1-s2.0-0743106694900353-main.pdf
[6] https://arxiv.org/html/1912.09713v2
[7] https://ijcai.org/proceedings/1977/68
[8] https://arxiv.org/pdf/math/0406077
[9] https://homes.cs.washington.edu/~weld/papers/chen-iui08.pdf
[10] https://owasp.org/www-community/attacks/Regular_expression_Denial_of_Service_-_ReDoS
[11] https://www.openpolicyagent.org/docs/policy-language
[12] https://www.openpolicyagent.org/docs/style-guide.md
