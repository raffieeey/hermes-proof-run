# Proposal: recover a guided step without weakening the gate

**Status:** proposed. This document changes no runtime behavior.

## Why

Proof Run's advantage over a Hermes skill is that a procedure can be recorded from a successful run and the plugin can enforce its action steps. But the current stop-on-failure rule treats an unambiguous rejection before a write the same as a timeout after a possible write.

In an independent scripted check on commit [136a157](https://github.com/raffieeey/hermes-proof-run/commit/136a15741c6652d33a93d514e8267aa39552c24d), the correct sequence passed 24/24 per arm. Across 24 matched inventory instances with a deliberate read-order mistake, the target rejected the first reservation in both arms. With corrected reads, unguided recovered 24/24 and guided recovered 0/24 because the run had stopped. These are scripted recovery checks, not estimates of model reliability. The first published live run documents the same failure pattern in six guided trials.

## Proposed behavior

Keep the current stop-and-hold behavior by default. Start with one opt-in adapter for the synthetic inventory target; do not interpret generic tool errors as permission to retry.

| Outcome | Behavior |
| --- | --- |
| Existing success | Advance as today. |
| The configured adapter conclusively attests that this attempt did not commit and names an allowlisted recoverable reason | Keep the same step and permit one corrected attempt, after collecting fresh required reads. |
| Unknown outcome, timeout, partial write, missing evidence, restart, or retry exhausted | Stop and hold. Do not retry or advance. |

The no-write evidence must come from a trusted host or explicitly registered target adapter, tied to the exact dispatch attempt; never from the model, arbitrary result text, or an inferred error code. If the host cannot supply that distinction, keep the current behavior. Do not change the behavior of always-on contracts.

For the inventory pilot, discard the failed step's read evidence and require a new request lookup followed by a new stock read before reopening the same action. Verify that the request and intended quantity are unchanged; only refresh fields that the existing procedure already binds to live reads. The corrected call must still pass the same action/argument checks and any normal host approval. Record the rejected attempt, why the retry was allowed, and the final outcome. A retry budget is per step, not reset by re-reading or an unrelated call.

## Acceptance tests

1. Corrected read order after an adapter-attested no-write rejection succeeds once, with exactly one reservation and independent read-back.
2. Repeating the same rejection exhausts the budget; changed intent or missing fresh reads is still blocked.
3. A timeout after a possible commit, an explicit partial write, or an ordinary error string stays held with no second dispatch.
4. Restart while awaiting recovery stays held; unrelated sessions and always-on contracts behave as before.
5. Verification uses target state, not the model's claim that the action worked.

## Compare against a Hermes skill

On the same held-out instances, use three matched arms: no extra guidance, a plain Hermes skill with the same procedure instructions, and that same guidance with the Proof Run gate enabled. Keep model, tools, inputs and call budget fixed. Include normal tasks as well as known-no-write and ambiguous-outcome cases. Report completion, corrected retries, incorrect or duplicate writes, tokens, latency and teaching cost separately. Score the actual target state. The [existing benchmark](../benchmarks/live-guided/README.md) is evidence that the workflow can run, not evidence of a reliability or cost advantage over a skill.
