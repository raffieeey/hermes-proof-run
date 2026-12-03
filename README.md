# Proof Run

**Show a frontier model the way once. Reuse the procedure with a cheaper model.**

Proof Run records the checks and actions of a successful Hermes task, makes the procedure inspectable, and checks covered actions when you reuse it.

**v0.5.0** · Hermes Agent plugin · MIT

[Watch or download the product overview (MP4)](https://github.com/raffieeey/hermes-proof-run/releases/download/v0.2.0/proof-run-overview.mp4)

## What's new in v0.5.0

- **Semantic selection rules:** a demonstrated list choice becomes an inspectable rule (eligibility flags, warehouse, full-quantity guard, best-fit or FEFO order), not a list index. The guide renders the rule and the gate resolves it against the fresh read, so the procedure transfers when batch order changes.
- **Randomized-layout transfer:** the guided-value benchmark shuffles each SKU's batch order per instance, so a positional replay cannot pass.
- **v0.4.0 retained:** per-step result guides, nested bindings, bounded no-write retries, excluded tools and the first guided-value result remain.

## What's new in v0.4.0

- **Per-step guidance:** `transform_tool_result` appends the current step with live values after each declared read or action, so a follower gets a refreshed instruction instead of one guide per user turn. The hook is fail-open and session-scoped.
- **Nested live bindings:** a recorded value from inside a read result (for example `inventory_read.batches[0].batch_id`) is stored as a path and resolved from the run's fresh read.
- **Bounded no-write retry:** a result that explicitly attests `state_changed: false` reopens the same gated step, up to two retries, with corrective guidance. Missing or conflicting attestation still stops the run.
- **Excluded tools:** `/proof save ... deny=tool1,tool2` records tools the procedure must never use; the guide lists them and the gate blocks them for the run's session.
- **Guided-value benchmark:** a policy-transfer benchmark where the target accepts any valid business action and the checker enforces the desk's priority, best-fit/FEFO and hazmat-warehouse rules. The retained result is in [`benchmarks/guided-value/`](benchmarks/guided-value/README.md).

## What's new in v0.3.2

The plugin manifest now declares the same `requires_hermes` floor as the catalog entry, which catalog rule 14 requires. Runtime behaviour is unchanged from 0.3.1.

## What's new in v0.3.1

- **Guided runs:** record a task once, `/proof save` it as a procedure with named inputs, then `/proof run` it on new values. The follower is told the steps before it acts and each action call is checked.
- **Interrupted runs stay held:** a plugin reload re-arms an unexpired guided run as stopped, blocking its action tools until `/proof cancel`.
- **Unreadable run state fails closed:** every effectful tool in that session is blocked until `/proof cancel`; read-only tools remain available.
- **New commands:** `/proof save`, `/proof pin` and `/proof unpin`. `/proof run` and `/proof inspect` also handle saved procedures.
- The guide is delivered by the standard `pre_llm_call` hook. Guided runs need no host patch and make no model-inference or network requests; the separate workflow mode can use local Ollama over loopback HTTP.
- Strict guard mode and checked-execution workflows are unchanged and separate.

See the [release notes](CHANGELOG.md#031---2026-11-16) for the full change list.

## Get started

Use Hermes Agent on a Linux host with the managed Python runtime for your host release (the pinned host source requires Python `>=3.11,<3.15`). The installer requires a full commit SHA, so resolve `main` first:

```sh
PLUGIN_SHA="$(git ls-remote https://github.com/raffieeey/hermes-proof-run.git refs/heads/main | cut -f1)"
test "${#PLUGIN_SHA}" -eq 40
hermes plugins install raffieeey/hermes-proof-run/proof-run --ref "$PLUGIN_SHA" --enable
```

v0.5.0 is prepared from this tree; the release tag is created after the randomized-layout result is retained. v0.4.0 and the earlier releases are tagged. The [upstream Hermes catalog entry](https://github.com/NousResearch/hermes-agent/blob/main/plugin-catalog/proof-run.yaml) still pins v0.1.0 at `36f3f4111b6d8cd5cf67d53eaf54e62148fcf3ca`, which predates these commands. The proposed update is in [docs/catalog-entry.yaml](docs/catalog-entry.yaml) and is not in the catalog yet.

Publishing a release does not update an already-installed plugin or running gateway automatically. Workflow execution also needs the [supported host setup](docs/host-integration.md).

## Guided runs

In the session where you will demonstrate the task:

```text
$ /proof start deploy ship the api
Recording 'deploy'. Do the task once, then /proof stop.

$ read_file {"path": "/srv/app/config.yaml"}
  -> {"content": "replicas: 3\nimage: api:2.1.0\n", "file_size": 29, "total_lines": 2, "truncated": false}

$ terminal {"command": "./deploy.sh api 2.1.0"}
  -> {"cwd": "/srv/app", "error": null, "exit_code": 0, "output": "deployed api 2.1.0 ok"}

$ /proof save version=2.1.0
Procedure 'deploy' saved (v1, unbound). Inputs: version. Start it with /proof run deploy version=<value>. Nothing is gated outside a run.

$ /proof run deploy version=2.2.0
Run started: 'deploy' step 1 of 1 with version=2.2.0. The next message carries the guide; every action call is checked.
```

`/proof save` uses the same recorder rules as `/proof stop`: at least one successful action, no failed call, no known secret patterns. Each `name=value` marks a demonstrated value as an input, so `version=2.1.0` becomes `{{version}}` inside `./deploy.sh api 2.1.0`. The contract is stored unbound with an added `procedure` block, in the same file and with the same versioning and history. It gates nothing outside a run.

### What the follower is told

The plugin returns this text from `pre_llm_call` for the run's session and nothing for any other session:

```text
Proof Run guided run 'deploy' (contract v1), step 1 of 1.
Bound inputs: version=2.2.0.
Procedure, in order. Perform each step's reads in the order shown, immediately before that step; a value read before a later read may be stale. A step marked NOW is the next one to perform: after it succeeds, continue with the next step even though this text still says NOW, because it is refreshed only on the next user turn.
1. [NOW] call terminal with arguments {"command": "./deploy.sh api 2.2.0"}
   read 1 before this step: read_file with arguments {"path": "/srv/app/config.yaml"}
Next: call terminal with arguments {"command": "./deploy.sh api 2.2.0"}.
Follow these steps exactly. Do not improvise with this procedure's tools (terminal). If a step is blocked or fails, stop and report it.
```

### What a block looks like

An off-procedure call to one of the procedure's action tools is blocked before it runs:

```text
$ terminal {"command": "rm -rf build"}
  BLOCKED: Proof Run: guided run 'deploy', step 1 of 1: expected terminal with arguments {"command": "./deploy.sh api 2.2.0"}. Nothing was executed.
```

The correct call then runs, and the next `pre_llm_call` returns a one-time note: `Proof Run guided run 'deploy' completed: all 1 step(s) succeeded and this procedure's tools are released in this session.`

### Commands

| Command | Behaviour |
|---|---|
| `/proof save [name=value ...]` | Ends the session's recording and saves it as a procedure. Each `name=value` marks a demonstrated value as an input. Does not activate any gate. |
| `/proof run <name> [name=value ...]` | Starts a run of a saved procedure in this session. If no procedure has that name, the existing workflow `run` handles it as before. |
| `/proof inspect <name>` | For a procedure: shows steps, inputs with demonstrated values, and the read facts that can be pinned. Otherwise the existing workflow `inspect`. |
| `/proof pin <name> <tool>.<field>` | Makes a recorded read fact a required precondition for each step that recorded it. |
| `/proof unpin <name> <tool>.<field>` | Removes a pinned fact. |
| `/proof cancel` | Also ends the session's run and releases its tools. |
| `/proof status` | Existing lines unchanged. A procedure's line also says `procedure`; an active or re-armed held run adds a line with its name, `step i of n` and state. |

`/proof start`, `stop`, `learn`, `rebind`, `unbind` and every workflow command keep their v0.2.0 behaviour. Arguments to `save` and `run` are split with shell-style quoting, so `msg="fix bug"` is one input. Input names match `[A-Za-z][A-Za-z0-9_]{0,31}`.

Example `inspect` output for the procedure above:

```text
$ /proof inspect deploy
Procedure 'deploy' (contract v1, bound=False)
Inputs: version=2.1.0
Step 1 of 1: terminal {"command": "./deploy.sh api {{version}}"}
  read read_file {"path": "/srv/app/config.yaml"}
    read_file.content = sha256:66d3780d91e32a7e28fd59a14ab4bd45e684a88413a81adfefc71cd03f9bfffe (unchanged since recording)
    read_file.total_lines = 2
    read_file.file_size = 29
    read_file.truncated = false
Run it with: /proof run deploy version=<str>
Read facts are advisory unless pinned with /proof pin; values a later action reuses from a read are always required live.
```

### What is checked

Checks apply in the run's session only.

- Read-only tools are always allowed. A successful read is remembered until the next action step completes, for at most 300 seconds.
- Tools that appear in no action step are untouched and do not clear remembered reads.
- A call to one of the procedure's action tools must equal the next step: same tool, and arguments equal to the template rendered from the run's inputs and fresh reads, with JSON types preserved. A live read value that has not been fetched fails closed. Anything else is blocked, and the message names `step i of n` and shows the expected tool and arguments.
- A pinned fact needs a remembered read of the rendered read arguments whose field equals the recorded value. A missing read or a different value blocks, and the message names `<tool>.<field>` and the current value. Pinning a digest field means "unchanged since recording".
- While an allowed step is still running, a second action call is blocked.
- A step succeeds when its result is not an error by the existing error rule (exit code, status, error fields, host metadata). Result text is not compared, so timestamps and durations do not matter and nothing is marked unproven.
- After the last step succeeds the run ends and the tools are released. If a step fails, or after 5 consecutive blocked attempts, the run stops and holds: the procedure's action tools stay blocked in that session, and `/proof cancel` or the end of the session releases them.

Pinning a fact makes the follower confirm it before the step that recorded it. `/proof pin health check_service_health.status` replies `Fact check_service_health.status is pinned for procedure 'health'. It is required before each step that recorded it.`

```text
$ terminal {"command": "./deploy.sh api 2.1.0"}
  BLOCKED: Proof Run: guided run 'health', step 1 of 1: fresh read data is missing (check_service_health.version); perform the required read before this action.

$ check_service_health {"service": "api"}
  -> {"status": "degraded", "version": "2.1.0"}

$ terminal {"command": "./deploy.sh api 2.1.0"}
  BLOCKED: Proof Run: guided run 'health', step 1 of 1: pinned fact check_service_health.status is degraded but the procedure requires healthy. Fix the cause, or /proof cancel.
```

### Limits

- This guides and checks a cooperative follower. It is not a sandbox: a model can still reach the same effect through a tool the procedure never used.
- The follower must reproduce each action's arguments itself. Very large arguments are a poor fit.
- A demonstration with a failed call cannot be saved; record a clean run.
- Inputs must appear in the recorded action arguments. A value that appears in no recorded action argument cannot become an input.
- By default only actions are checked. Reads are advisory unless pinned, except values a later action reuses from a read, which must come from a successful matching read in the same run.
- A plugin reload does not resume a run. A durable marker re-arms it as stopped and held, blocking its action tools until `/proof cancel`; markers older than 24 hours are ignored and removed. A marker that cannot be read or understood holds its session or every session until `/proof cancel` instead of being dropped. `/proof cancel` does not delete a marker file that holds every session; its reply says how many remain, and they hold every session again after the next reload until repaired or removed.
- The strict guard and the checked-execution workflow engine are unchanged and separate.

## Strict guard mode

`/proof start` and `/proof stop` keep their v0.2.0 behaviour. `/proof stop` turns the recording into a profile-wide, always-on gate keyed by tool name, with exact demonstrated arguments and fresh matching reads required again.

In the Hermes session where you will demonstrate the task:

```text
/proof start deploy-api
```

Ask your frontier model to perform the task, including its normal read checks and actions. When it has finished:

```text
/proof stop
```

Switch to your preferred cheaper model through Hermes and repeat the task. Proof Run checks the recorded action arguments and requires fresh matching reads before covered mutations. A skipped check or changed protected action is blocked before that call runs.

A strict guard gates that tool name in every session of the profile, so recording a general tool such as `terminal` blocks all other uses of it until `/proof unbind`.

Use any model or provider configured in Hermes for guarded repeats. There is no model-size requirement. When you intentionally change the task, use `/proof rebind deploy-api`, demonstrate the new version, then `/proof stop`.

## Three ways to reuse a demonstration

| Mode | Use it for | Setup |
|---|---|---|
| Guided runs | New input values, with the follower told the steps and checked step by step in one session | Standard Hermes plugin installation |
| Strict guard mode | Reusing the recorded checks and exact action arguments with your chosen Hermes model | Standard Hermes plugin installation |
| Reviewed workflows | New input IDs, explicit bindings, ordered execution, stored runs and recovery | [Supported workflow host](docs/host-integration.md) |

Guided runs use `/proof start`, `/proof save`, `/proof run` and `/proof cancel`. Guarded mode uses `/proof start` and `/proof stop`. Workflow mode uses a separate capture, review and promotion flow so you control which inputs, decisions and effects may vary. `/proof capture finish` saves a trace without activating a guarded contract; an existing legacy recording does not automatically become a runnable workflow.

## Checked-execution workflows (needs the host patch)

**Requires the version-matched checked-execution host patch in the [setup guide](docs/host-integration.md).** Installing the plugin alone does not enable workflow execution. A host without the required API returns `HOST_CAPABILITY_MISSING`; the runner does not fall back to unchecked dispatch.

The v0.2.0 workflow command path supports **at most one effect (mutation) and one bounded decision per workflow**. `/proof prepare` recognizes a fixed catalog of example-ticket and service-health/deploy tool names. Other tool integrations require implementation work, not just different review JSON.

With that setup:

1. `/proof capture start route-ticket` starts a teaching trace.
2. Demonstrate the task through checked tools.
3. `/proof capture finish` saves the trace.
4. Compile the trace with `/proof prepare route-ticket <review-json>`, using the bindings and policy in the [complete example review bundle](scripts/run_actual_host_journey.py).
5. `/proof inspect route-ticket` shows the actual bindings, policy, checks and model route.
6. `/proof promote route-ticket <revision>` makes the exact revision just inspected available. Use `1` only if that is the inspected candidate's revision.
7. `/proof run route-ticket {"ticket_id":"T-22"}` starts a stored run on the new input.

Promotion authorizes that immutable workflow revision without executing its business effects. Subsequent runs reuse the standing review on new inputs; normal Hermes tool checks and approvals still apply.

The runner performs the sequence, checks live state, enforces the reviewed effect and records its outcome. `/proof run` returns a run ID: use `/proof show <run-id>` to inspect its state and evidence rather than treating the initial acknowledgement as task completion. A verified effect readback does not independently verify that the follower's decision was correct.

The [complete synthetic ticket example](scripts/run_actual_host_journey.py) includes a review bundle and shows the registered-command path from capture through target verification. The [host setup guide](docs/host-integration.md) walks through running it.

## Useful commands

### Guided runs

| Command | Purpose |
|---|---|
| `/proof start <name> [intent]` | Start a recording; `/proof save` turns it into a procedure |
| `/proof save [name=value ...]` | Save the recording as a procedure with those inputs |
| `/proof run <name> [name=value ...]` | Start a guided run with those inputs |
| `/proof inspect <name>` | Show steps, inputs and pinnable read facts |
| `/proof pin <name> <tool>.<field>` | Require a recorded read fact before its steps |
| `/proof unpin <name> <tool>.<field>` | Remove that requirement |
| `/proof cancel` | End the session's run or recording and release its tools |
| `/proof status` | Show contracts and the session's run |

### Strict guard mode

| Command | Purpose |
|---|---|
| `/proof start <name> [intent]` | Start a session-local demonstration |
| `/proof stop` | Save a valid demonstration and activate its exact-action guard |
| `/proof status` | View saved guarded contracts |
| `/proof learn <name> [N]` | Capture the current session's recent tool buffer, up to 100 calls |
| `/proof rebind <name>` | Demonstrate an intentional change |
| `/proof cancel` | Discard the current guarded recording |
| `/proof unbind <name>` | Stop enforcing one guarded contract |

### Reviewed workflows

| Command | Purpose |
|---|---|
| `/proof capture start <name> [intent]` | Start a trace-only teaching capture |
| `/proof capture finish` | Save the captured trace without activating a legacy guard |
| `/proof capture cancel` | Discard the current workflow capture |
| `/proof prepare <name> [review-json]` | Compile a trace and review bundle into a candidate workflow |
| `/proof inspect <name>` | Inspect the candidate's bindings, policy, authority, checks and model route |
| `/proof promote <name> <revision>` | Authorize that reviewed revision without running its business effects |
| `/proof run <name> [inputs-json]` | Start a stored run of the promoted workflow on the supplied inputs |
| `/proof runs` | List workflow runs |
| `/proof show <run-id>` | Inspect a run and its evidence |
| `/proof cancel-run <run-id>` | Request cancellation; an already-dispatched effect may still complete. Check the run status |
| `/proof resume <run-id>` | Resume or reconcile using the original operation identity, not a fresh mutation |

Optional `review-json` and `inputs-json` arguments are single JSON objects. See the [workflow design](docs/design.md#public-commands) and [example review bundle](scripts/run_actual_host_journey.py) for the detailed input and policy format. A captured example does not grant new authority or infer safe input ranges.

## Model routes

Guided runs use whatever model the session uses; the plugin calls no model itself. Guarded repeats use any model or provider configured in Hermes. Workflows use an explicit route: a model-free control or a bounded local Ollama follower over loopback HTTP. The built-in follower selects an authorized ticket queue or abstains; the runtime executes the sequence. There is no integrated cloud workflow adapter or silent provider fallback. The cloud pilot below evaluates a separate guide-and-tools setup.

## Try the local walkthrough

From a clone of this repository:

```sh
python3 scripts/guided_demo.py
python3 scripts/demo_runner.py --out ./demo-result.json
```

`scripts/guided_demo.py` loads the plugin through a context that offers only `register_command` and `register_hook`, records a deploy task, saves it with an input, runs it on a new value, and prints the guide text, a blocked call, the completion note and a pinned-fact block. It makes no model calls; the "follower" is the script itself.

`scripts/demo_runner.py` is a fixture-data walkthrough that covers teaching, review, promotion, execution and stored target readback. It uses a scripted teacher and a model-free control, so you can inspect the mechanics without an API key.

For the full registered-command path through the patched Hermes host, use the isolated [workflow host self-test](docs/host-integration.md#check-the-complete-workflow). That example is also scripted and makes no model calls; it is not a frontier-to-cheaper-model quality benchmark.

## Cloud follower results

In our first paired cloud tool-following pilot, the same models received identical tasks, policy, tools and a five-call budget. Adding the reviewed frontier teacher guide changed full workflow completion as follows:

| Follower | Policy + tools | With teacher guide |
|---|---:|---:|
| `gpt-oss:20b` | 0/2 | 1/2 |
| `gemma4:31b` | 1/2 | 2/2 |

All eight runs reserved the correct quantity. Most missed completions ran out of calls before the closing step. Guided runs used about 22% more reported tokens. See the [measured results, methodology and offline replay](benchmarks/cloud-following-pilot/README.md) for the full comparison. This separate cloud pilot does not change the workflow runner's built-in local Ollama backend.

### Guided-value benchmark

The v0.5.0 benchmark tests the full guided package against no procedure on twelve fixed fulfilment-desk templates, with each SKU's **batch order shuffled per instance**. The target enforces safety only; the checker enforces the desk's priority, best-fit/FEFO, hazmat-warehouse and closing rules. Five matched instances per arm per task, `gpt-6-luna` teaching and `deepseek/deepseek-v4.1-flash-fast` following, 120/120 planned runs and 12/12 procedures saved:

| Arm | n | Passed | Pass rate | 95% Wilson |
|---|---:|---:|---:|---|
| Guided | 60 | 60 | **100.0%** | 94.0 to 100.0 |
| Unguided | 60 | 38 | **63.3%** | 50.7 to 74.4 |

**Difference +36.7 points, +57.9% relative.** Twenty-two matched pairs passed only under guided and none passed only under unguided (McNemar p = 4.77e-7); the pooled Newcombe interval is +24.1 to +49.3 and a task-cluster bootstrap is +18.3 to +58.3. The guided arm had zero target rejections; the unguided failures were 13 `place_hold`, 7 out-of-order processing, 1 `update_request` and 1 wrong batch. The 30-point threshold is met by the point estimate, not established as a lower bound. The shuffled layouts make this a semantic transfer test: every guided procedure resolves an inferred selection rule (best-fit, FEFO, warehouse, eligibility, full-quantity guard) against the fresh read, not a demonstrated index. The hand-authored exclusion list remains part of the guided package. See the [full result, per-task counts, costs and claim ceiling](benchmarks/guided-value/README.md).

### Live guided-run check

The retained results in [benchmarks/live-guided/results.json](benchmarks/live-guided/results.json) report a synthetic inventory task run with a real `AIAgent.run_conversation`: one `glm-5.3` teacher run, four `glm-5.3-flash` guided runs on a different request ID and SKU, and three unguided runs with the same follower. All seven follower runs are reported as complete with the stated readback and mutation checks.

| Arm | Passed | API calls per run | Reported total tokens |
|---|---:|---:|---:|
| Guided `glm-5.3-flash` | 4/4 | 5 | 15,832–16,174 |
| Unguided `glm-5.3-flash` | 3/3 | 6 | 16,707–16,733 |

This is one small task with four guided and three unguided samples. The harness and per-run transcript were not retained, so the reported live execution path and fresh-read bindings cannot be independently checked from the aggregate JSON. The report does not establish general superiority, token savings after teaching cost, or model quality. The code-level live-binding behavior is covered by the plugin tests.

## Test the release

```sh
python3 -m pip install 'jsonschema>=4.18,<5'
cd proof-run
PYTHONPATH=. python3 -m unittest discover -s tests -v
cd ..
python3 -m unittest discover -s benchmarks/cloud-following-pilot -p 'test_*.py' -v
python3 benchmarks/cloud-following-pilot/replay.py
```

At the v0.3.1 preparation tree the plugin suite had 187 tests: 146 tests at the v0.2.0 tag, 19 frozen guided-run acceptance tests, 13 persistence, validation, live-binding, hook-order, input-templating and malformed-command regression tests, and 9 durability/fail-closed regression tests. The current suite has 235 tests: 230 plugin behaviour tests and 5 catalog-folder checks. The 230 are those 187 plus 22 fail-closed regression tests (8 malformed-run-state and 14 marker load-failure tests), 9 guide-fidelity tests and 12 guided-strength tests. The benchmark adds 10 driver tests and offline replay of 39 responses across 8 trials. These commands make no model calls. [Verification details](docs/verification.md) document the host checks and individual evidence records.

## How protection works

Guided runs compare each action call against the rendered next step in that session and release the procedure's tools when the run ends. Covered actions in strict guard mode retain their JSON types and exact values unless an operator explicitly reviews workflow bindings. Reads are session-bound, expire, and are consumed before covered mutations. A mismatching outcome pauses the affected contract until it is re-demonstrated.

Keep plugin state in a private, trusted directory. Read the [safety and storage reference](docs/safety.md) for tool coverage, freshness and filesystem behavior, and the [workflow design](docs/design.md) for identity, authorization and recovery.

## Architecture

The release documents its implementation structure and boundaries. The [implementation map](docs/tdd-implementation.md) links the v0.2.0 design areas to code and tests; the [design reference](docs/design.md) describes the workflow data model and execution phases. The [guided-run design](docs/guided-runs.md) covers procedures, run state and verdicts.

## Background

Proof Run is a Hermes Agent Plugin Hackathon entry. Adjacent work includes workflow-record, crash-test, agent-replay/agentrec and Agent Behavioral Contracts. Proof Run combines demonstration capture, reviewable contracts, pre-execution checks and operator-controlled reuse.
