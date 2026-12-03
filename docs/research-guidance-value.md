# Research memo: the value of procedural guidance for LLM agents, and how to measure it honestly

Scope: evidence on why demonstrated workflows and procedural guidance improve LLM
agent task success, why unguided agents fail on multi-step tool tasks, and how to
design a fair benchmark that can support a guided-vs-unguided gap claim. Every
citation below was fetched and checked against the cited page (arXiv abstract
pages) before inclusion; numbers quoted are the papers' own measured results,
not our estimates. Vendor blog claims are treated as marketing and are not
cited as evidence.

## 1. Evidence that guidance and reused procedure improve agent success

**Agent Workflow Memory (AWM)** (Wang, Mao, Fried, Neubig; arXiv:2409.07429,
ICML 2025) is the most direct evidence for Proof Run's premise. AWM induces
reusable, abstracted routines ("workflows") from successful agent trajectories
and injects them into the agent's memory to guide later generations. On WebArena
it raised success rate from 15.0% (BrowserGym ax-tree baseline, same GPT-4
model) to 35.5% — a 51.1% relative improvement — while *reducing* steps per task
(5.9 vs 7.9), and it surpassed SteP, a system using 14 human-expert-written
workflows for the same environment. Two details matter for us beyond the
headline. First, the abstractions, not the examples, do the work: AWM's
abstracted sub-routines beat Synapse's retrieval of concrete full trajectories
on Mind2Web element accuracy (50.6 vs 41.6), because concrete examples bias
element selection toward the demo's specific values. Second, the authors report
a real failure mode of guidance: agents sometimes follow a workflow where they
should diverge from it, which is one argument for pairing guidance with a
tool-boundary gate rather than trusting the guide blindly.

**Voyager** (Wang et al.; arXiv:2305.16291) shows the same effect in an embodied
domain through its skill library ablation: removing the skill library makes the
agent plateau in later exploration, and a skill library built in one Minecraft
world transfers to a fresh world for zero-shot novel tasks, while ReAct,
Reflexion and AutoGPT baselines fail all zero-shot tasks (0/3 within 50
iterations). The measured mechanism is compounding: temporally extended,
compositional skills are built on earlier skills, which vanilla prompting
cannot replicate.

**ExpeL** (Zhao et al.; arXiv:2308.10144, AAAI 2024) separates two kinds of
procedural knowledge: retrieved successful trajectories and distilled natural
language "insights". Its own analysis shows the two contribute differently by
task type — insights dominate on HotpotQA, trajectory recall dominates on
ALFWorld — which is a measured warning against assuming one guide format fits
all tasks. It also confirms the cheapest form of guidance is not free: gains
come from *curated* experience; unfiltered experience is not automatically
helpful.

**τ-bench** (Yao et al.; arXiv:2406.12045) provides the cleanest
procedure-as-text evidence and the most sobering baseline numbers. τ-bench
gives the agent a domain policy document alongside API tools. Removing the
policy from the system prompt costs GPT-4o 22.4 absolute points on τ-airline
(33.2 → 10.8) but only 4.4 points on τ-retail (61.2 → 56.8). Reading: guidance
pays most exactly where the correct procedure is *not* recoverable from
commonsense — the regime a fulfilment desk lives in. Also measured there:
GPT-4o succeeds on under 50% of tasks on average and pass^8 (all 8 trials
succeed) drops below 25% in retail, so single-run pass rates overstate
reliability, and multiple trials per task are not optional in a fair benchmark.

Distinction to keep: AWM/Voyager/ExpeL evidence is about guidance derived from
demonstrated experience; τ-bench is about guidance written as rules. Both
predict gains; a fair benchmark must be able to tell them apart (Section 3).

## 2. Why unguided agents fail on multi-step tool tasks

**Long-horizon compounding.** WebArena (Zhou et al.; arXiv:2307.13854, ICLR
2024) is the canonical measurement: the best GPT-4 agent reached 14.41%
end-to-end success vs 78.24% for humans on the same tasks. Each step is an
opportunity to err, and errors compound across the trajectory; nothing in a
bare prompt holds a 10-step plan together.

**Ordered state dependencies.** ToolSandbox (Lu et al.; arXiv:2408.04682, NAACL
2025 Findings) formalizes what "ordering" failure means: stateful tools with
implicit dependencies (a message tool that fails while cellular service is off;
nested dependencies like low-battery mode blocking enabling it). 44% of its
toolset is stateful, and it shows State Dependency, Canonicalization and
Insufficient Information tasks challenge even frontier models. An unguided
agent discovers dependencies by trial and error, burning budget; a demonstrated
workflow encodes the dependency order up front.

**Argument and decision errors, and omitted closing steps.** τ-bench's manual
failure breakdown of GPT-4o trajectories attributes ~55% of failures to wrong
arguments or wrong/omitted information returned to the user, and ~25% to wrong
decision-making against domain rules — with the concrete example of an agent
exchanging one item immediately instead of collecting the full item list first,
which the policy forbids but the agent did not read as binding. The same class
of failure covers omission of closing steps: skipping confirmation before a
write, never verifying the final state. These are exactly the errors a
step-by-step guide with a gate on effectful steps is designed to prevent.

**Repetitive loops and derailment by bad observations.** ReAct (Yao et al.;
arXiv:2210.03629, ICLR 2023) documents in its own error analysis that 23% of
ReAct's HotpotQA errors came from uninformative search results that derailed
reasoning, and that its agents get stuck repeating prior thoughts/actions.
An unguided agent has no external anchor for what "still on track" looks like,
so one bad tool response cascades.

**Distractor tools.** With a wide tool surface, plausible-but-wrong tools sit
next to the right one (a cheaper model must choose, not just call). τ-bench
already shows failures with only ~15 tools per domain; ToolSandbox adds
hallucination minefields (calling tools that cannot complete the task) as a
first-class failure class. The smaller the model, the sharper this failure
becomes — which is the regime Proof Run targets (cheap follower model).

**Untrusted observations.** Tool outputs are data, not instructions, but
unguided agents treat them as guidance. Greshake et al. (arXiv:2302.12173)
demonstrate indirect prompt injection: prompts planted in retrieved content can
hijack LLM-integrated applications, "manipulate the application's
functionality, and control how and if other APIs are called". In a fulfilment
desk, order notes, customer messages and web lookups are all injection
surfaces. A guide plus a tool-boundary gate gives the follower a fixed allowlist
of effectful actions, which is a mitigation (not a cure) for observation-driven
deviation.

## 3. Benchmark design: what a fair guided-vs-unguided measurement requires

**Leakage.** Benchmark contamination inflates scores whenever test content can
reach training data (survey: Xu et al., arXiv:2406.04244 — and its worse
variant, paraphrase-based contamination that defeats string-overlap
detection). For Proof Run the leakage risk is internal, not just external: the
*guide* is written by the teacher from a demonstration, so if the guide encodes
task-specific constants that only fit the demo instance, the benchmark measures
memorization of one instance, not transferable procedure. Controls: (a) guides
must be abstracted to placeholders and validated on a held-out sibling
instance; (b) the follower must never see the demo instance's literals; (c)
guide content must be frozen before the eval run and never updated using eval
outcomes (eval feedback would be a second leakage channel); (d) task instances
should be freshly authored and not drawn from public suites the follower model
may have memorized.

**Matched controls.** The comparison is guided-follower vs unguided-follower
with the *same* cheap model, same tool list, same system-prompt shell, same
user simulator, same step/token budget, same temperature and same number of
trials. The only difference between arms is the guide (present vs absent).
Anything else is a confound.

**Within-task pairing and clustering.** Miller (Anthropic; arXiv:2411.00640)
gives the statistical playbook: evals are experiments; report standard errors;
prefer paired-difference analysis because "the question list is shared across
models" — in our case the task list is shared across arms, so paired per-task
differences remove task-difficulty variance and focus variance on behavior;
and cluster standard errors by task template, because Miller's own tables show
clustered SEs can exceed naive SEs by ~3× (DROP: 1.34 vs 0.44). Ignoring
clustering with tasks grouped in families will understate uncertainty and
manufacture significance.

**Sample size and power.** Use power analysis before running (Miller's
recommendation). As an honest illustration for a ≥30-point claim with stated
assumptions — unguided ≈ 40% success, guided ≈ 70%, 40% of paired observations
discordant with a 75/25 split toward guided — a McNemar-style calculation
gives: ~0.46 power at 24 paired observations, ~0.71 at 48, ~0.79 at 60, ~0.93
at 96. With 12 tasks × 2 instances = 24 paired observations *per arm-pair* at
k=1 trial, clustering by template (design effect ≈ 2, i.e. effective n halved)
makes the benchmark underpowered on its own: 12 tasks × 5 trials = 60 paired
observations per arm ≈ 0.79 power, and 12 tasks × 10 trials ≈ 0.93. Conclusion:
a 12-task benchmark with k=1 cannot carry a ≥30-point headline claim; it needs
either ≥5 trials per task with pairing by template, or a pooled analysis with
cluster-robust intervals, and the assumptions behind the power statement must
be published with the result.

**Third arm: rules-as-text.** Without it, "guidance helps" conflates two
hypotheses: *any* procedural text helps (τ-bench policy ablation) vs
*demonstrated-then-abstracted workflow* helps. Arm C receives procedural text
of matched token count (domain rules, tool descriptions, cautions) but no
workflow steps or demonstration trace. If guided > rules-as-text ≈ unguided,
the claimed value is in the demonstrated procedure; if rules-as-text ≈
guided, the honest claim shrinks to "procedural text helps", which τ-bench
already established.

**Reliability metric.** Report pass^k, not just pass^1 (τ-bench): the
probability all k trials succeed per task, averaged. A guide that raises
pass^1 but not pass^k made the agent better on average, not dependable —
relevant for a desk product.

**Claim ceilings.** Write down what the result does not show: same cheap model
and same domain only; tasks within the distribution the demo covers (state the
near/far transfer split); no claim about the follower model's general ability;
no claim about the teacher model's general ability; single environment family;
user-simulator stochasticity means effects are estimates with intervals, not
constants. Vendor-adjacent claims ("agents do X% better with our method")
without matched controls, trial counts and intervals are marketing and must be
labeled as such in any memo that cites them.

## 4. Concrete recommendations for the 12-task fulfilment-desk benchmark

1. **Task structure.** 6 task templates (refund, return, address change, order
   lookup, exchange/replacement, cancellation) × 2 fresh instances each = 12
   tasks. Each task requires ≥3 read steps, ≥1 effectful write, ≥1
   verification step, and contains at least one distractor tool call the
   correct procedure does not need, and one stateful dependency (a step that
   fails unless an earlier step ran).
2. **Teacher/follower split.** Teacher demonstrates template i on instance A;
   the guide is abstracted to placeholders and validated on a held-out
   instance A' before eval; the follower is evaluated on instance B, which it
   has never seen. Optionally add one far-transfer template with no
   demonstration, reported separately.
3. **Arms.** A = unguided follower (no guide), B = guided follower, C =
   rules-as-text with token count matched to B's guide. All arms: same model,
   same tools (including distractors), same shell prompt, same step/token
   budget, same user-simulator configuration.
4. **Tool-boundary gate.** The gate enforces an identical allowlist of
   effectful tools in all arms and blocks writes outside the guide's granted
   surface in arm B only if the unguided arms would not be allowed them
   either — the gate must not be a capability the other arms lack. Log every
   gate event so the guided arm's success is attributable to following a
   correct procedure, not to a privilege the baseline lacked.
5. **Scoring.** Primary metric: exact final-state match (τ-bench-style DB
   state comparison) — objective and forgiving of path variation. Secondary:
   milestone completion (ToolSandbox-style) for diagnosis, steps, tokens,
   gate-block counts. Report pass^1 and pass^k (k = 5 minimum for a headline
   claim; 10 preferred).
6. **Statistical reporting.** Per-task paired outcome table across arms;
   McNemar test or paired permutation test on arm-pair differences; cluster
   (template-level) robust standard errors; 95% CIs on each arm's rate and on
   the paired difference; a pre-stated power calculation with its assumptions;
   raw trajectories published so failures are auditable. A ≥30-point claim is
   supported only if the paired-difference CI excludes 0 *and* the clustered
   interval does.
7. **Honesty rules.** Freeze the guide before eval; never tune tasks or guide
   after seeing results; report every failure with its cause (wrong tool,
   wrong argument, ordering, omission, injection-following); label every
   number as measured or estimated; keep vendor claims out of evidence
   sections entirely.

## Sources (all verified by direct fetch of the cited page)

- Agent Workflow Memory — https://arxiv.org/abs/2409.07429
- Voyager — https://arxiv.org/abs/2305.16291
- ExpeL: LLM Agents Are Experiential Learners — https://arxiv.org/abs/2308.10144
- τ-bench — https://arxiv.org/abs/2406.12045
- WebArena — https://arxiv.org/abs/2307.13854
- ToolSandbox — https://arxiv.org/abs/2408.04682
- ReAct — https://arxiv.org/abs/2210.03629
- Indirect prompt injection (Greshake et al.) — https://arxiv.org/abs/2302.12173
- Benchmark data contamination survey (Xu et al.) — https://arxiv.org/abs/2406.04244
- Adding Error Bars to Evals (Miller, Anthropic) — https://arxiv.org/abs/2411.00640
