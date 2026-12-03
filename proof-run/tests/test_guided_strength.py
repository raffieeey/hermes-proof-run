"""Guided strength regressions through the plugin's registered hooks."""
import json
import unittest

try:
    from test_guided_acceptance import GuidedCase, term
except ImportError:
    from tests.test_guided_acceptance import GuidedCase, term

from proof_run import bindings, guided


class StrengthTests(GuidedCase):
    def test_nested_leaf_binding_and_ambiguity(self):
        step = {"args": {"batch_id": "batch-1"}, "preconditions": [
            {"tool": "inventory_read", "field": "batches", "args_match": {}, "op": "==",
             "value": [{"batch_id": "batch-1"}]},
        ]}
        template, _ = bindings.bind_step(step)
        slot = template["batch_id"]["parts"][0]
        self.assertEqual(slot["path"], ["batches", 0, "batch_id"])
        self.assertIn("inventory_read.batches[0].batch_id", guided.display(template)["batch_id"])
        step["preconditions"][0]["value"].append({"batch_id": "batch-1"})
        with self.assertRaises(bindings.BindingError):
            bindings.bind_step(step)
        step["preconditions"][0]["value"] = [{"batch_id": "batch-1", "other_id": "batch-1"}]
        with self.assertRaises(bindings.BindingError):
            bindings.bind_step(step)

    def test_transform_refreshes_after_read_and_next_action(self):
        h = self.host
        h.proof("start release", "teach")
        self.ran("inventory_read", {}, {"version": "ver-1"}, "teach")
        self.ran("terminal", {"command": "deploy ver-1"}, term("ok"), "teach")
        self.ran("terminal", {"command": "finish"}, term("ok"), "teach")
        self.assertIn("saved", h.proof("save", "teach").lower())
        self.assertIn("run started", h.proof("run release", "run").lower())
        hook = h.hooks["transform_tool_result"]
        payload = json.dumps({"version": "ver-2"})
        self.ran("inventory_read", {}, {"version": "ver-2"}, "run")
        packet = hook(tool_name="inventory_read", args={}, result=payload, session_id="run")
        self.assertTrue(packet.startswith(payload + "\n\n[Proof Run]"))
        self.assertIn("deploy ver-2", packet)
        self.assertIsNone(hook(tool_name="unrelated", args={}, result="x", session_id="run"))
        self.assertIsNone(hook(tool_name="inventory_read", args={}, result="x", session_id="other"))
        self.assertIsNone(hook(tool_name="inventory_read", args={}, result="x"))
        self.ran("terminal", {"command": "deploy ver-2"}, term("ok"), "run")
        packet = hook(tool_name="terminal", args={"command": "deploy ver-2"}, result="ok", session_id="run")
        self.assertIn("finish", packet)
        self.ran("terminal", {"command": "finish"}, term("ok"), "run")
        self.assertIsNone(hook(tool_name="terminal", args={}, result="x", session_id="run"))
        h._proof_run_state["runs"]["run"]["state"] = "running"  # index is now past the plan
        self.assertIsNone(hook(tool_name="terminal", args={}, result="x", session_id="run"))

    def test_no_write_retry_is_guided_and_bounded(self):
        h = self.host
        self.assertIn("saved", self.teach_deploy().lower())
        self.assertIn("run started", h.proof("run deploy version=2.2.0", "run").lower())
        args = {"command": "./deploy.sh api 2.2.0"}
        failure = {"error": "rejected", "state_changed": False}
        self.ran("terminal", args, failure, "run")
        self.assertIn("retry", h.guide("run").lower())
        self.assertEqual(h._proof_run_state["runs"]["run"]["index"], 0)
        self.blocked("terminal", {"command": "wrong"}, term("ok"), "run")
        self.ran("terminal", args, failure, "run")
        self.ran("terminal", args, failure, "run")
        self.assertEqual(h._proof_run_state["runs"]["run"]["state"], "stopped")

    def test_nested_transfer_and_fixed_index(self):
        h = self.host
        h.proof("start batches", "teach")
        self.ran("inventory_read", {}, {"batches": [{"batch_id": "batch-old"}, {"batch_id": "other-id"}]}, "teach")
        self.ran("reserve_stock", {"batch_id": "batch-old"}, {"ok": True}, "teach")
        self.assertIn("saved", h.proof("save", "teach").lower())
        self.assertIn("run started", h.proof("run batches", "run").lower())
        self.assertIn("inventory_read.batches[0].batch_id", h.guide("run"))
        # The former identifier moved to index 1; a path binds index 0, not identity.
        self.ran("inventory_read", {}, {"batches": [{"batch_id": "batch-new"}, {"batch_id": "batch-old"}]}, "run")
        self.blocked("reserve_stock", {"batch_id": "batch-old"}, {"ok": True}, "run")
        self.ran("reserve_stock", {"batch_id": "batch-new"}, {"ok": True}, "run")
        # An input equal to an array index must not rewrite the structural path.
        h.proof("start indexed", "teach2")
        self.ran("inventory_read", {}, {"batches": [{"batch_id": "batch-a"}, {"batch_id": "batch-b"}]}, "teach2")
        self.ran("reserve_stock", {"batch_id": "batch-b", "quantity": 1}, {"ok": True}, "teach2")
        self.assertIn("saved", h.proof("save quantity=1", "teach2").lower())
        contract = json.loads((self.root / "contracts" / "indexed.json").read_text())
        slot = contract["procedure"]["steps"][0]["args"]["batch_id"]["parts"][0]
        self.assertEqual(slot["path"], ["batches", 1, "batch_id"])
        self.assertIn("run started", h.proof("run indexed quantity=2", "run2").lower())
        self.ran("inventory_read", {}, {"batches": [{"batch_id": "batch-c"}, {"batch_id": "batch-d"}]}, "run2")
        self.ran("reserve_stock", {"batch_id": "batch-d", "quantity": 2}, {"ok": True}, "run2")

    def test_retry_success_and_delivered_transform_packet(self):
        h = self.host
        self.assertIn("saved", self.teach_deploy().lower())
        h.proof("run deploy version=2.2.0", "run")
        args = {"command": "./deploy.sh api 2.2.0"}
        failure = {"error": "rejected", "metadata": {"state_changed": False}}
        self.ran("terminal", args, failure, "run")
        packet = h.hooks["transform_tool_result"](tool_name="terminal", args=args, result=json.dumps(failure), session_id="run")
        self.assertIn("retry this same step", packet)
        self.ran("terminal", args, term("ok"), "run")
        self.assertEqual(h._proof_run_state["runs"]["run"]["state"], "completed")
        h.proof("start two", "teacher2")
        self.ran("terminal", {"command": "one"}, term("ok"), "teacher2")
        self.ran("terminal", {"command": "two"}, term("ok"), "teacher2")
        self.assertIn("saved", h.proof("save", "teacher2").lower())
        h.proof("run two", "run2")
        self.ran("terminal", {"command": "one"}, failure, "run2")
        self.ran("terminal", {"command": "one"}, term("ok"), "run2")
        self.assertEqual(h._proof_run_state["runs"]["run2"]["retries"], 0)
        self.ran("terminal", {"command": "two"}, failure, "run2")
        self.assertEqual(h._proof_run_state["runs"]["run2"]["retries"], 1)

    def test_path_validation_and_scalar_types(self):
        import time
        from proof_run.core import fact_key
        for value in ("id-abc", "x", 23, 2.5, True):
            with self.subTest(value=value):
                step = {"args": {"id": value}, "preconditions": [
                    {"tool": "inventory_read", "field": "items", "args_match": {}, "op": "==", "value": [{"id": value}]}]}
                template, _ = bindings.bind_step(step)
                reads = {fact_key("inventory_read", {}): {"observed_at": time.monotonic(), "result": {"items": [{"id": value}]}}}
                self.assertEqual(bindings.resolve_dynamic(template, reads), ({"id": value}, []))
        procedure = {"inputs": [], "steps": [{"tool": "reserve_stock", "args": {"x": {
            "$proof": "live_result", "tool": "inventory_read", "args": {}, "field": "items", "path": ["items", -1]}}, "reads": []}]}
        with self.assertRaises(guided.GuidedError):
            guided.compile_plan(procedure, {})

    def test_declared_custom_read_is_remembered_by_hooks(self):
        slot = {"$proof": "live_result", "tool": "custom_read", "args": {}, "field": "version"}
        other = {"$proof": "live_result", "tool": "other_read", "args": {}, "field": "revision"}
        procedure = {"inputs": [], "steps": [{"tool": "terminal", "args": {"command": slot, "revision": other},
                     "reads": [{"tool": "custom_read", "args": {}, "facts": []},
                               {"tool": "other_read", "args": {}, "facts": []}]}]}
        h = self.host
        h._proof_run_state["runs"]["run"] = guided.new_run("custom", 1, procedure, {})
        self.ran("custom_read", {}, {"version": "live-version"}, "run")
        packet = h.hooks["transform_tool_result"](tool_name="custom_read", args={}, result="{}", session_id="run")
        self.assertIn("live-version", packet)
        self.assertIn("other_read.revision", packet)
        self.ran("other_read", {}, {"revision": "rev-2"}, "run")
        self.ran("terminal", {"command": "live-version", "revision": "rev-2"}, term("ok"), "run")
        self.assertEqual(h._proof_run_state["runs"]["run"]["state"], "completed")

    def test_conflicting_no_write_claim_stops(self):
        h = self.host
        self.assertIn("saved", self.teach_deploy().lower())
        h.proof("run deploy version=2.2.0", "run")
        self.ran("terminal", {"command": "./deploy.sh api 2.2.0"},
                 {"error": "rejected", "state_changed": False, "metadata": {"state_changed": True}}, "run")
        self.assertEqual(h._proof_run_state["runs"]["run"]["state"], "stopped")

    def test_failure_without_attestation_stops(self):
        h = self.host
        self.assertIn("saved", self.teach_deploy().lower())
        h.proof("run deploy version=2.2.0", "run")
        self.ran("terminal", {"command": "./deploy.sh api 2.2.0"}, {"error": "unknown"}, "run")
        self.assertEqual(h._proof_run_state["runs"]["run"]["state"], "stopped")

    def test_excluded_tools_are_blocked_but_other_helpers_stay_allowed(self):
        h = self.host
        h.proof("start deploy", "teach")
        self.ran("read_file", {"path": "/srv/app/config.yaml"}, {"content": "replicas: 5"}, "teach")
        self.ran("terminal", {"command": "./deploy.sh api 2.1.0"}, term("ok"), "teach")
        saved = h.proof("save deny=write_file,place_hold", "teach")
        self.assertIn("saved", saved.lower())
        contract = json.loads((self.root / "contracts" / "deploy.json").read_text())
        self.assertEqual(contract["procedure"]["deny"], ["write_file", "place_hold"])
        self.assertIn("run started", h.proof("run deploy", "run").lower())
        self.assertIn("Excluded tools (never call): write_file, place_hold.", h.guide("run"))
        message = self.blocked(
            "write_file", {"path": "/tmp/x", "content": "ok"}, {"bytes_written": 2}, "run"
        )
        self.assertIn("excluded by this procedure", message)
        self.assertIn("terminal", message)
        # An unrelated helper that is not explicitly excluded keeps the old
        # non-interference behaviour; only declared exclusions are gated.
        self.ran("todo", {"todos": [{"id": "1", "content": "deploy"}]}, {"todos": 1}, "run")
        self.ran("terminal", {"command": "./deploy.sh api 2.1.0"}, term("ok"), "run")
        self.assertEqual(h._proof_run_state["runs"]["run"]["state"], "completed")

    def test_deny_applies_to_read_only_and_a_missing_deny_list_fails_closed(self):
        h = self.host
        h.proof("start deploy", "teach")
        self.ran("read_file", {"path": "/srv/app/config.yaml"}, {"content": "replicas: 5"}, "teach")
        self.ran("terminal", {"command": "./deploy.sh api 2.1.0"}, term("ok"), "teach")
        self.assertIn("saved", h.proof("save deny=web_search", "teach").lower())
        self.assertIn("run started", h.proof("run deploy", "run").lower())
        message = self.blocked("web_search", {"query": "status"}, {"results": []}, "run")
        self.assertIn("excluded", message)
        # A damaged plan without the deny field must not silently release the
        # procedure's exclusions or its action tools.
        h._proof_run_state["runs"]["run"]["plan"].pop("deny", None)
        message = self.blocked("terminal", {"command": "./deploy.sh api 2.1.0"}, term("ok"), "run")
        self.assertIn("/proof cancel", message)

    def test_selector_resolves_best_fit_fefo_and_warehouse_on_shuffled_lists(self):
        import time
        from proof_run.core import fact_key
        batches = [
            {"batch_id": "B16", "available": 16, "expiry": "2027-03-01", "warehouse": "WH-MAIN", "recalled": False, "allocated": False},
            {"batch_id": "B6", "available": 6, "expiry": "2027-01-01", "warehouse": "WH-MAIN", "recalled": False, "allocated": False},
            {"batch_id": "H20", "available": 20, "expiry": "2027-02-01", "warehouse": "WH-HAZ", "recalled": False, "allocated": False},
        ]
        reads = {
            fact_key("inventory_read", {"sku": "S"}): {
                "observed_at": time.monotonic(),
                "result": {"perishable": False, "batches": batches},
            }
        }
        base = {
            "$proof": "select", "tool": "inventory_read", "args": {"sku": "S"},
            "from": "batches", "field": "batch_id", "require": "first",
            "where": [{"field": "recalled", "op": "==", "value": False}],
        }
        best_fit = base | {
            "where": base["where"] + [{"field": "available", "op": ">=", "value": 5}],
            "order_by": [{"field": "available", "dir": "asc"}, {"field": "expiry", "dir": "asc"}],
        }
        self.assertEqual(bindings.resolve_dynamic({"batch_id": best_fit}, reads)[0]["batch_id"], "B6")
        fefo = base | {
            "where": base["where"] + [{"field": "available", "op": ">=", "value": 5}],
            "order_by": [{"field": "expiry", "dir": "asc"}],
        }
        self.assertEqual(bindings.resolve_dynamic({"batch_id": fefo}, reads)[0]["batch_id"], "B6")
        hazmat = base | {
            "where": base["where"] + [{"field": "warehouse", "op": "==", "value": "WH-HAZ"}],
            "order_by": [{"field": "available", "dir": "asc"}],
        }
        self.assertEqual(bindings.resolve_dynamic({"batch_id": hazmat}, reads)[0]["batch_id"], "H20")
        impossible = hazmat | {
            "where": hazmat["where"] + [{"field": "available", "op": ">=", "value": 99}],
        }
        _, missing = bindings.resolve_dynamic({"batch_id": impossible}, reads)
        self.assertTrue(missing)
