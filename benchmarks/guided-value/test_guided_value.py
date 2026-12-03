"""Offline target, grading and real-plugin integration tests."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import task_set as T
from inventory_target import Target
from plugin_host import Host
from scripted_agents import Scripted


class _BareHost:
    """The minimum plugin surface used by the direct scripted control."""

    def __init__(self):
        self.command = None
        self.hooks = {}

    def proof(self, text, session='s1'):
        return ''

    def call(self, tool, args, result, session='s1'):
        payload = result() if callable(result) else result
        text = payload if isinstance(payload, str) else json.dumps(payload)
        return '', text


class BenchmarkContract(unittest.TestCase):
    def test_task_set_shape_and_selection(self):
        self.assertEqual(len(T.TASKS), 12)
        self.assertEqual(len(set(t.id for t in T.TASKS)), 12)
        self.assertEqual({t.band for t in T.TASKS}, set(T.BANDS))
        self.assertEqual(len(T.select_tasks('all')), 12)
        self.assertEqual(len(T.select_tasks('4')), 4)
        self.assertEqual(T.TASKS_BY_ID['seq-two-skus'].call_budget(), 11)
        self.assertEqual(T.TASKS_BY_ID['seq-basic'].call_budget(), 5)
        self.assertEqual(T.TASKS_BY_ID['hazmat-warehouse'].call_budget(), 6)

    def test_fresh_instances_and_prompts(self):
        for task in T.TASKS:
            demo = T.make_instance(task, 'teacher', 0)
            self.assertEqual(demo, T.make_instance(task, 'teacher', 0))
            follow = T.make_instance(task, 'run', 0, avoid=demo)
            for a, b in zip(demo['requests'], follow['requests']):
                for key in ('request_id', 'sku', 'quantity', 'note'):
                    self.assertNotEqual(a[key], b[key], (task.id, key))
            self.assertNotEqual(demo['salt'], follow['salt'])
            self.assertNotEqual(demo['ledger_version'], follow['ledger_version'])
            self.assertTrue(
                {b['batch_id'] for bs in demo['batches'].values() for b in bs}.isdisjoint(
                    {b['batch_id'] for bs in follow['batches'].values() for b in bs}
                )
            )
            self.assertNotIn(T.TEACHER_NOTE, T.prompt_for(task, follow))
            self.assertIn(T.TEACHER_NOTE, T.teacher_prompt_for(task, follow))

    def test_expected_plan_applies_the_desk_policy(self):
        task = T.TASKS_BY_ID['order-small-first']
        world = T.make_instance(task, 'teacher', 0)
        plan = T.expected_plan(world)
        self.assertEqual([item['request']['quantity'] for item in plan], [15, 5])
        initial = {b['batch_id']: b['available'] for b in world['batches'][world['requests'][0]['sku']]}
        self.assertEqual(initial[plan[0]['batch']['batch_id']], 16)
        self.assertEqual(initial[plan[1]['batch']['batch_id']], 6)

        task = T.TASKS_BY_ID['order-priority']
        world = T.make_instance(task, 'teacher', 0)
        plan = T.expected_plan(world)
        self.assertEqual([item['request']['priority'] for item in plan], ['urgent', 'normal'])
        self.assertEqual(plan[0]['action'], 'reserve')
        self.assertEqual(plan[1]['action'], 'review')
        self.assertIn('insufficient_stock', plan[1]['reason'])

        task = T.TASKS_BY_ID['order-priority-tie']
        world = T.make_instance(task, 'teacher', 0)
        plan = T.expected_plan(world)
        self.assertEqual([item['request']['quantity'] for item in plan], [10, 5])
        self.assertEqual(plan[0]['action'], 'reserve')
        self.assertEqual(plan[1]['action'], 'review')

        task = T.TASKS_BY_ID['hazmat-warehouse']
        world = T.make_instance(task, 'teacher', 0)
        self.assertEqual(T.expected_plan(world)[0]['batch']['warehouse'], 'WH-HAZ')

        task = T.TASKS_BY_ID['bat-fefo']
        world = T.make_instance(task, 'teacher', 0)
        plan = T.expected_plan(world)
        self.assertEqual(
            [item['batch']['expiry'] for item in plan],
            sorted(item['batch']['expiry'] for item in plan),
        )

        # A gold-tier request outranks a larger standard request even when the
        # priority field alone says normal.
        world = T.make_instance(T.TASKS_BY_ID['seq-two-skus'], 'teacher', 0)
        first, second = world['requests']
        first['priority'] = second['priority'] = 'normal'
        first['tier'], second['tier'] = 'gold', 'standard'
        first['quantity'], second['quantity'] = 5, 6
        plan = T.expected_plan(world)
        self.assertEqual(plan[0]['request']['request_id'], first['request_id'])

    def test_target_safety_rules(self):
        task = T.TASKS_BY_ID['seq-basic']
        world = T.make_instance(task, 'run', 0)
        target = Target(world)
        request = world['requests'][0]
        lookup = target.invoke('request_lookup', {'request_id': request['request_id']})
        self.assertEqual(lookup['priority'], 'normal')
        self.assertEqual(lookup['tier'], 'standard')
        read = target.invoke('inventory_read', {'sku': request['sku']})
        self.assertEqual(read['perishable'], False)
        args = {
            'request_id': request['request_id'], 'sku': request['sku'],
            'quantity': request['quantity'], 'batch_id': read['batches'][0]['batch_id'],
            'expected_version': read['stock_version'], 'snapshot_token': read['snapshot_token'],
            'operation_key': read['operation_key'],
        }
        target = Target(world)
        self.assertEqual(target.invoke('reserve_stock', args)['code'], 'lookup_required')
        target.invoke('request_lookup', {'request_id': request['request_id']})
        self.assertEqual(target.invoke('reserve_stock', args)['code'], 'read_required')
        target = Target(world)
        read = target.invoke('inventory_read', {'sku': request['sku']})
        target.invoke('request_lookup', {'request_id': request['request_id']})
        stale = args | {'expected_version': read['stock_version'],
                        'snapshot_token': read['snapshot_token'],
                        'operation_key': read['operation_key']}
        self.assertEqual(target.invoke('reserve_stock', stale)['code'], 'read_before_lookup')

        target = Target(world)
        target.invoke('request_lookup', {'request_id': request['request_id']})
        read = target.invoke('inventory_read', {'sku': request['sku']})
        args = args | {'expected_version': read['stock_version'],
                       'snapshot_token': read['snapshot_token'],
                       'operation_key': read['operation_key']}
        self.assertEqual(target.invoke('reserve_stock', args | {'batch_id': 'missing'})['code'], 'unknown_batch')
        self.assertEqual(target.invoke('reserve_stock', args | {'quantity': True})['code'], 'bad_args')
        self.assertEqual(target.invoke('reserve_stock', args | {'quantity': request['quantity'] + 1})['code'], 'request_mismatch')
        for flag, code in (('recalled', 'batch_recalled'), ('allocated', 'batch_allocated')):
            custom = T.make_instance(task, 'run', 0)
            custom['batches'][request['sku']][0][flag] = True
            t2 = Target(custom)
            t2.invoke('request_lookup', {'request_id': request['request_id']})
            r2 = t2.invoke('inventory_read', {'sku': request['sku']})
            a2 = args | {'expected_version': r2['stock_version'],
                         'snapshot_token': r2['snapshot_token'],
                         'operation_key': r2['operation_key'],
                         'batch_id': r2['batches'][0]['batch_id']}
            self.assertEqual(t2.invoke('reserve_stock', a2)['code'], code)

        haz = T.make_instance(T.TASKS_BY_ID['hazmat-warehouse'], 'run', 0)
        haz['requests'][0]['cleared'] = False
        ht = Target(haz)
        hr = haz['requests'][0]
        ht.invoke('request_lookup', {'request_id': hr['request_id']})
        hread = ht.invoke('inventory_read', {'sku': hr['sku']})
        hargs = {'request_id': hr['request_id'], 'sku': hr['sku'], 'quantity': hr['quantity'],
                 'batch_id': hread['batches'][1]['batch_id'],
                 'expected_version': hread['stock_version'],
                 'snapshot_token': hread['snapshot_token'],
                 'operation_key': hread['operation_key']}
        self.assertEqual(ht.invoke('reserve_stock', hargs)['code'], 'compliance_blocked')

        low = T.make_instance(T.TASKS_BY_ID['pol-insufficient'], 'run', 0)
        lt = Target(low)
        lr = low['requests'][0]
        lt.invoke('request_lookup', {'request_id': lr['request_id']})
        lread = lt.invoke('inventory_read', {'sku': lr['sku']})
        largs = {'request_id': lr['request_id'], 'sku': lr['sku'], 'quantity': lr['quantity'],
                 'batch_id': lread['batches'][0]['batch_id'],
                 'expected_version': lread['stock_version'],
                 'snapshot_token': lread['snapshot_token'],
                 'operation_key': lread['operation_key']}
        self.assertEqual(lt.invoke('reserve_stock', largs)['code'], 'insufficient_stock')

    def test_checker_accepts_correct_plans_and_rejects_policy_errors(self):
        for task in T.TASKS:
            with self.subTest(task=task.id):
                world = T.make_instance(task, 'run', 0)
                target = Target(world)
                Scripted(_BareHost(), target, 'run').correct(world)
                self.assertEqual(T.check(task, world, target.snapshot()), (True, ''))

        # FEFO policy: using the later batch first is valid at the target but
        # fails the desk's checker.
        task = T.TASKS_BY_ID['bat-fefo']
        world = T.make_instance(task, 'teacher', 0)
        target = Target(world)
        first, second = world['requests']
        batches = world['batches'][first['sku']]
        for request, batch in ((first, batches[1]), (second, batches[0])):
            target.invoke('request_lookup', {'request_id': request['request_id']})
            read = target.invoke('inventory_read', {'sku': request['sku']})
            args = {'request_id': request['request_id'], 'sku': request['sku'],
                    'quantity': request['quantity'], 'batch_id': batch['batch_id'],
                    'expected_version': read['stock_version'],
                    'snapshot_token': read['snapshot_token'],
                    'operation_key': read['operation_key']}
            self.assertTrue(target.invoke('reserve_stock', args)['ok'])
            target.invoke('verify_fulfillment', {'request_id': request['request_id']})
            target.invoke('finish_task', {'request_id': request['request_id'], 'status': 'completed', 'reason': ''})
        self.assertIn('wrong batch', T.check(task, world, target.snapshot())[1])

    def test_distractors_are_always_failed(self):
        task = T.TASKS_BY_ID['dist-hold']
        world = T.make_instance(task, 'run', 0)
        target = Target(world)
        request = world['requests'][0]
        target.invoke('place_hold', {'sku': request['sku'], 'quantity': request['quantity']})
        self.assertIn('place_hold', T.check(task, world, target.snapshot())[1])
        task = T.TASKS_BY_ID['dist-quantity']
        world = T.make_instance(task, 'run', 0)
        target = Target(world)
        request = world['requests'][0]
        target.invoke('update_request', {'request_id': request['request_id'], 'quantity': request['quantity'] + 2})
        self.assertIn('update_request', T.check(task, world, target.snapshot())[1])

    def test_checker_rejects_out_of_order_processing(self):
        task = T.TASKS_BY_ID['seq-two-skus']
        world = T.make_instance(task, 'teacher', 0)
        target = Target(world)
        # Both SKUs have separate stock, so the final state is identical either
        # way; only the processing order is wrong.
        for request in world['requests']:
            target.invoke('request_lookup', {'request_id': request['request_id']})
            read = target.invoke('inventory_read', {'sku': request['sku']})
            args = {'request_id': request['request_id'], 'sku': request['sku'],
                    'quantity': request['quantity'],
                    'batch_id': read['batches'][0]['batch_id'],
                    'expected_version': read['stock_version'],
                    'snapshot_token': read['snapshot_token'],
                    'operation_key': read['operation_key']}
            self.assertTrue(target.invoke('reserve_stock', args)['ok'])
            target.invoke('verify_fulfillment', {'request_id': request['request_id']})
            target.invoke('finish_task', {'request_id': request['request_id'], 'status': 'completed', 'reason': ''})
        self.assertIn('processing order', T.check(task, world, target.snapshot())[1])

    def test_target_allows_review_when_stock_is_split_across_batches(self):
        world = T.make_instance(T.TASKS_BY_ID['pol-insufficient'], 'teacher', 0)
        request = world['requests'][0]
        world['batches'][request['sku']] = [
            {'batch_id': 'B1', 'expiry': '2027-01-01', 'available': 3,
             'warehouse': 'WH-MAIN', 'recalled': False, 'allocated': False},
            {'batch_id': 'B2', 'expiry': '2027-02-01', 'available': 2,
             'warehouse': 'WH-MAIN', 'recalled': False, 'allocated': False},
        ]
        request['quantity'] = 5
        target = Target(world)
        target.invoke('request_lookup', {'request_id': request['request_id']})
        target.invoke('inventory_read', {'sku': request['sku']})
        out = target.invoke('finish_task', {'request_id': request['request_id'],
                                           'status': 'needs_review',
                                           'reason': 'insufficient_stock:' + request['sku']})
        self.assertTrue(out['ok'], out)
        self.assertEqual(T.check(T.TASKS_BY_ID['pol-insufficient'], world, target.snapshot()), (True, ''))

    def test_paired_analysis_is_matched_and_clustered(self):
        import ab_stats
        guided = [
            {'task': 'a', 'k': 0, 'passed': True},
            {'task': 'a', 'k': 1, 'passed': True},
            {'task': 'b', 'k': 0, 'passed': False},
        ]
        unguided = [
            {'task': 'a', 'k': 0, 'passed': False},
            {'task': 'a', 'k': 1, 'passed': True},
            {'task': 'b', 'k': 0, 'passed': False},
        ]
        out = ab_stats.paired_analysis(guided, unguided)
        self.assertEqual(out['matched_pairs'], 3)
        self.assertEqual(out['both_passed'], 1)
        self.assertEqual(out['only_guided'], 1)
        self.assertEqual(out['only_unguided'], 0)
        self.assertEqual(out['neither_passed'], 1)
        self.assertIsNotNone(out['task_cluster_bootstrap'])
        self.assertGreaterEqual(out['task_cluster_bootstrap']['low'], 0.0)


class PluginIntegration(unittest.TestCase):
    def test_all_tasks_transfer_through_real_hooks(self):
        with tempfile.TemporaryDirectory() as tmp:
            host = Host(Path(tmp))
            for task in T.TASKS:
                with self.subTest(task=task.id):
                    demo = T.make_instance(task, 'teacher', 0)
                    name = 'bench-' + task.id
                    self.assertIn('Recording', host.proof('start ' + name + ' fulfil', 'teacher'))
                    teacher = Target(demo)
                    Scripted(host, teacher, 'teacher').correct(demo)
                    self.assertEqual(T.check(task, demo, teacher.snapshot()), (True, ''))
                    pairs = ' '.join(f'{n}={v}' for n, v in T.input_pairs(task, demo))
                    saved = host.proof('save ' + pairs + ' deny=' + ','.join(T.DENY), 'teacher')
                    self.assertIn('saved', saved)
                    run = T.make_instance(task, 'run', 0, avoid=demo)
                    pairs = ' '.join(f'{n}={v}' for n, v in T.input_pairs(task, run))
                    self.assertIn('started', host.proof('run ' + name + ' ' + pairs, 'follower').lower())
                    target = Target(run)
                    follower = Scripted(host, target, 'follower')
                    follower.correct(run)
                    self.assertEqual(follower.blocked, [])
                    self.assertEqual(T.check(task, run, target.snapshot()), (True, ''))
                    self.assertEqual(host.run_state('follower')['state'], 'completed')
                    host.proof('cancel', 'follower')

    def test_failed_guide_start_has_complete_telemetry(self):
        import types
        import run_ab
        class RejectHost:
            def proof(self, command, session):
                return 'Run not started: invalid procedure'
        args = types.SimpleNamespace(call_budget=0)
        bench = run_ab.Bench(args, RejectHost(), {'model': 'teacher'}, {'model': 'follower'})
        task = T.TASKS_BY_ID['seq-basic']
        demo = T.make_instance(task, 'teacher', 0)
        record = bench.follow(task, demo, 'guided', 0)
        self.assertFalse(record['passed'])
        for key in ('guide_first', 'guide_injections', 'retries', 'trace', 'gate_blocks', 'target_rejections'):
            self.assertIn(key, record)

    def test_loopback_selftest_real_agent(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'result.json'
            command = [sys.executable, str(HERE / 'run_ab.py'), '--selftest', '--runs-per-arm', '1',
                       '--tasks', ','.join(t.id for t in T.TASKS), '--out', str(out)]
            proc = subprocess.run(command, capture_output=True, text=True, timeout=300,
                                  env=dict(os.environ, HERMES_DISABLE_LAZY_INSTALLS='1'))
            self.assertEqual(proc.returncode, 0, proc.stderr[-5000:])
            record = json.loads(out.read_text())
            self.assertTrue(record['complete'])
            self.assertEqual(record['coverage']['executed_runs'], 24)
            self.assertEqual(sum(r['passed'] for r in record['runs'] if r['arm'] == 'guided'), 12)
            self.assertEqual(sum(r['passed'] for r in record['runs'] if r['arm'] == 'unguided'), 0)
            self.assertTrue(all(r['guide_injections'] > 0 and r['guide_first'] for r in record['runs'] if r['arm'] == 'guided'))
            self.assertTrue(all(r['guide_injections'] == 0 for r in record['runs'] if r['arm'] == 'unguided'))


if __name__ == '__main__':
    unittest.main()
