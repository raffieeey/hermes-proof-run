# Proof Run plugin

v0.5.0.

Proof Run records a successful Hermes task at the tool boundary and saves it as a procedure with named inputs. A guided run tells a cheaper follower each step and checks every action before it executes; strict exact guards and checked-execution workflows remain available beside it.

The plugin needs only the standard plugin surface: the `/proof` command and the `pre_tool_call`, `post_tool_call`, `pre_llm_call`, `transform_tool_result` and `on_session_finalize` hooks. Guided runs themselves make no model-inference or network requests; the separate workflow backend can use local Ollama over loopback HTTP. It is distributed under the [MIT License](LICENSE).

## Guided runs
```text
$ /proof start deploy ship the api -> Recording 'deploy'. Do the task once, then /proof stop.
$ read_file {"path": "/srv/app/config.yaml"} -> {"content": "replicas: 3\\nimage: api:2.1.0\\n", "file_size": 29, "total_lines": 2, "truncated": false}
$ terminal {"command": "./deploy.sh api 2.1.0"} -> {"cwd": "/srv/app", "error": null, "exit_code": 0, "output": "deployed api 2.1.0 ok"}
$ /proof save version=2.1.0 -> Procedure 'deploy' saved (v1, unbound). Inputs: version. Start it with /proof run deploy version=<value>. Nothing is gated outside a run.
$ /proof run deploy version=2.2.0 -> Run started: 'deploy' step 1 of 1 with version=2.2.0. The next message carries the guide; every action call is checked.
```
The suite has 235 tests: 230 plugin behaviour tests and 5 catalog-folder checks. The 5 catalog-folder checks are in `tests/test_catalog_folder.py`, which asserts this split against the test files. The 230 behaviour tests are the 187 at the v0.3.1 preparation tree (commit `9de5f4e`), 22 fail-closed regression tests, 9 guide-fidelity tests in `tests/test_guided_fidelity.py`, and 12 guided-strength tests in `tests/test_guided_strength.py`. The 187 comprise the 146 tests at the v0.2.0 tag, 19 frozen guided-run acceptance tests in `tests/test_guided_acceptance.py`, 13 persistence, live-binding, hook-order, input-templating, validation and malformed-command regression tests across `tests/test_guided_persistence.py` and `tests/test_guided_transfer.py`, and 9 reload-durability and fail-closed tests in `tests/test_guided_durability.py`. The 22 later tests are 8 malformed-run-state tests in `tests/test_guided_malformed_state.py` and 14 marker load-failure tests added to `tests/test_guided_durability.py`; re-count with the suite command below. The plugin runtime has no third-party dependencies; only some schema tests use `jsonschema`. The in-process host-verification receipt reports 25 checks passed, 0 failed and 0 network attempts ([receipt](https://github.com/raffieeey/hermes-proof-run/blob/main/docs/host-verification-2026-11-16.json)). It is not a live Telegram or gateway test.

The saved contract is unbound and carries a `procedure` block with the recorded action steps and the `version` slot. Nothing is gated until a run starts. On every turn of the run's session, `pre_llm_call` returns the guide:

For declared reads and actions, `transform_tool_result` can append a session-local current-step update after the result. This advisory hook is fail-open, and hosts that do not forward it or select another plugin's transform will not deliver the update. The tool-result parser strips this plugin's own `[Proof Run]` suffix before parsing the target JSON, so a second observer or a scripted benchmark provider still sees the original result. A nested list binding falls back to its recorded numeric index only when no semantic selector can be inferred; it is not a search for an entity after reordering. A failed action can be retried twice at the same gated step only when its result or host metadata explicitly says `state_changed: false`. This is the target's assertion, not independent proof that no write occurred; use it only with trustworthy targets.

`/proof save` also accepts `deny=tool1,tool2`: those tools are stored in the procedure, listed in the guide as excluded, and blocked at the tool boundary for the run's session. A denied tool must not also be one of the procedure's reads or actions. This is how a demonstration records "never use the hold/distractor tool" without relying on the follower to obey prose alone.

When a demonstrated action argument selects an item from a read-result list, the compiler stores a **selection rule** rather than a list index. The rule is a bounded JSON predicate over eligibility flags, warehouse, a full-quantity guard and a policy order: smallest sufficient available quantity (best fit) for non-perishable stock, earliest expiry (FEFO) for perishable stock, with stable ID ordering. The guide renders the rule, for example `select batch_id from inventory_read.batches where recalled == false, allocated == false, warehouse == "WH-HAZ", available >= {{fresh request_lookup.quantity}} order by available asc, expiry asc, batch_id asc`; the gate resolves it against the fresh read. The save reply says how many rules were inferred and points at `/proof inspect`; a rule that does not select the demonstrated item, or a list with no semantic fields, keeps the positional binding.

```text
Proof Run guided run 'deploy' (contract v1), step 1 of 1.
Bound inputs: version=2.2.0.
Procedure, in order. Perform each step's reads in the order shown, immediately before that step; a value read before a later read may be stale. A step marked NOW is the next one to perform: after it succeeds, continue with the next step. Tool-result updates may refresh this guide; if unavailable, follow the remaining steps in order.
1. [NOW] call terminal with arguments {"command": "./deploy.sh api 2.2.0"}
   read 1 before this step: read_file with arguments {"path": "/srv/app/config.yaml"}
Next: call terminal with arguments {"command": "./deploy.sh api 2.2.0"}.
Follow these steps exactly. Do not improvise with this procedure's tools (terminal). If a step is blocked or fails, stop and report it.
```

A call to one of the procedure's action tools that does not equal the rendered next step is blocked before it runs:

```text
$ terminal {"command": "rm -rf build"}
  BLOCKED: Proof Run: guided run 'deploy', step 1 of 1: expected terminal with arguments {"command": "./deploy.sh api 2.2.0"}. Nothing was executed.
```

The correct call then runs, and the next `pre_llm_call` returns a one-time note: `Proof Run guided run 'deploy' completed: all 1 step(s) succeeded and this procedure's tools are released in this session.`

Reads are advisory unless pinned, except values a later action reuses from a read. Those are required live: a fresh snapshot token, stock version, revision, or request ID is resolved from a matching read in the run. `/proof pin <name> <tool>.<field>` makes another recorded read fact required.

## Commands

| Command | Behaviour |
|---|---|
| `/proof start <name> [intent]` | Start a recording in this session |
| `/proof save [name=value ...]` | Save the recording as a procedure; each `name=value` marks an input |
| `/proof run <name> [name=value ...]` | Start a guided run of a procedure with those inputs |
| `/proof inspect <name>` | Show a procedure's steps, inputs and pinnable read facts |
| `/proof pin <name> <tool>.<field>` | Require a recorded read fact before the steps that recorded it |
| `/proof unpin <name> <tool>.<field>` | Remove that requirement |
| `/proof cancel` | End this session's recording or run and release its tools |
| `/proof status` | Show saved contracts, and the session's run when one is active |
| `/proof stop` | End the recording and activate a strict exact gate |
| `/proof learn <name> [N]` | Record the current session's recent tool buffer as a strict guard |
| `/proof rebind <name>` | Re-demonstrate an existing contract |
| `/proof unbind <name>` | Stop enforcing one strict guard |
| `/proof capture start\|finish\|cancel` | Trace-only teaching capture for workflows |
| `/proof prepare <name> [json]` | Compile a trace and review bundle into a workflow candidate |
| `/proof promote <name> <revision>` | Authorize a reviewed workflow revision |
| `/proof runs`, `/proof show`, `/proof cancel-run`, `/proof resume` | Stored workflow runs and recovery |

`/proof run` and `/proof inspect` handle a saved procedure when a contract of that name has a `procedure` block; otherwise they keep the v0.2.0 workflow behaviour. Only one run is active per session, and a run refuses while the session is recording or the contract is bound as a strict guard.

## Tests

From this directory:

```sh
python3 -m pip install 'jsonschema>=4.18,<5'
PYTHONPATH=. python3 -m unittest discover -s tests -v
```

`scripts/guided_demo.py` in the repository root prints the transcript quoted above from a temporary data directory, with a context that offers only `register_command` and `register_hook`.

## Strict guard mode

`/proof stop` saves the recording as a bound contract and gates that tool name in every session of the profile. Actions must match the demonstrated arguments exactly, and fresh matching reads are required again; a mismatch pauses the contract until it is re-demonstrated. `/proof unbind <name>` stops enforcing it.

A strict guard gates that tool name in every session of the profile, so recording a general tool such as `terminal` blocks all other uses of it until `/proof unbind`.

## Checked-execution workflows

Checked-workflow execution code and commands ship in the plugin, but stock Hermes does not provide the required checked-execution API. The workflow path needs the host patch in [docs/host-integration.md](https://github.com/raffieeey/hermes-proof-run/blob/main/docs/host-integration.md) and [integration/hermes-checked-execution.patch](https://github.com/raffieeey/hermes-proof-run/blob/main/integration/hermes-checked-execution.patch); a host without that API returns `HOST_CAPABILITY_MISSING` rather than falling back to unchecked dispatch. Workflows support at most one effect and one bounded decision each, and `/proof prepare` recognizes a fixed catalog of example tool names.

`scripts/demo_runner.py` is a scripted teacher, not a frontier demonstration. `scripts/verify_host.py` exercises a real, pre-provisioned Hermes host, and `scripts/run_actual_host_journey.py` is the explicit actual-host opt-in using registered `/proof` commands. This plugin does not train models.

## Limits

- Guided runs check a cooperative follower and are not a sandbox. A model can still reach the same effect through a tool the procedure never used.
- Only the procedure's action tools are gated, and only in the run's session. Reads are advisory unless pinned, except values a later action reuses from a read, which must come from a fresh matching read.
- Step success is the absence of an error result, not a content match, so result text is never compared.
- The follower must reproduce each action's arguments itself; very large arguments are a poor fit.
- A plugin reload does not resume an interrupted run. A durable marker re-arms it as stopped and held, blocking its action tools until `/proof cancel`; markers older than 24 hours are ignored and removed. A marker that cannot be read or understood holds its session or every session until `/proof cancel` instead of being dropped. `/proof cancel` does not delete a marker file that holds every session; its reply says how many remain, and they hold every session again after the next reload until repaired or removed.
- A demonstration with a failed call cannot be saved; record a clean run.
- The strict guard and the checked-execution workflow engine are unchanged and separate from guided runs.
