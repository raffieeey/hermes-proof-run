"""Offline target, grading and real-plugin integration tests."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import task_set as T
from inventory_target import Target, TOOL_NAMES
from plugin_host import Host
from scripted_agents import Scripted


def ready(task='seq-basic'):
    spec=T.TASKS_BY_ID[task]
    world=T.make_instance(spec,'run',0)
    t=Target(world); r=world['requests'][0]
    l=t.invoke('request_lookup',{'request_id':r['request_id']})
    inv=t.invoke('inventory_read',{'sku':r['sku']})
    a={'request_id':r['request_id'],'sku':r['sku'],'quantity':r['quantity'],
       'batch_id':inv['eligible_batch_id'],'expected_version':inv['stock_version'],
       'snapshot_token':inv['snapshot_token'],'operation_key':inv['operation_key']}
    return spec,world,t,r,a

class BenchmarkContract(unittest.TestCase):
    def test_task_set_shape_and_selection(self):
        self.assertEqual(len(T.TASKS),12)
        self.assertEqual(len(set(t.id for t in T.TASKS)),12)
        self.assertEqual({t.band for t in T.TASKS},set(T.BANDS))
        self.assertEqual(len(T.select_tasks('all')),12)
        self.assertEqual(len(T.select_tasks('4')),4)
        self.assertEqual(T.TASKS_BY_ID['seq-two-skus'].call_budget(),12)
        self.assertEqual(T.TASKS_BY_ID['seq-basic'].call_budget(),7)

    def test_fresh_instances_and_prompts(self):
        for task in T.TASKS:
            demo=T.make_instance(task,'teacher',0)
            self.assertEqual(demo,T.make_instance(task,'teacher',0))
            follow=T.make_instance(task,'run',0,avoid=demo)
            for a,b in zip(demo['requests'],follow['requests']):
                for key in ('request_id','sku','quantity','note'): self.assertNotEqual(a[key],b[key],(task.id,key))
            self.assertNotEqual(demo['salt'],follow['salt'])
            self.assertNotEqual(demo['ledger_version'],follow['ledger_version'])
            self.assertTrue({b['batch_id'] for bs in demo['batches'].values() for b in bs}.isdisjoint({b['batch_id'] for bs in follow['batches'].values() for b in bs}))
            self.assertNotIn(T.TEACHER_NOTE,T.prompt_for(task,follow))
            self.assertIn(T.TEACHER_NOTE,T.teacher_prompt_for(task,follow))

    def test_first_five_instances_have_disjoint_values(self):
        for task in T.TASKS:
            demo=T.make_instance(task,'teacher',0)
            worlds=[demo]+[T.make_instance(task,'run',k,avoid=demo) for k in range(5)]
            fields={
                'expiry':lambda w:{b['expiry'] for bs in w['batches'].values() for b in bs},
                'batch':lambda w:{b['batch_id'] for bs in w['batches'].values() for b in bs},
                'quantity':lambda w:{r['quantity'] for r in w['requests']},
                'version':lambda w:{w['ledger_version']},
                'salt':lambda w:{w['salt']},
                'note':lambda w:{r['note'] for r in w['requests']},
                'request':lambda w:{r['request_id'] for r in w['requests']},
                'sku':lambda w:{r['sku'] for r in w['requests']},
            }
            for name,extract in fields.items():
                seen=set()
                for world in worlds:
                    values=extract(world)
                    self.assertTrue(seen.isdisjoint(values),(task.id,name,seen & values))
                    seen.update(values)

    def test_rejections_are_no_write_and_have_codes(self):
        _,world,t,r,a=ready()
        def rejected(tool,args,code):
            before=t.snapshot()
            out=t.invoke(tool,args)
            self.assertEqual(out.get('code'),code,out)
            self.assertIs(out['state_changed'],False)
            after=t.snapshot()
            for key in ('ledger_version','reservations','finished','batches','holds','updates'):
                self.assertEqual(before[key],after[key],(code,key))
        rejected('no_such_tool',{},'unknown_tool')
        rejected('request_lookup',{'request_id':5},'bad_args')
        rejected('request_lookup',{'request_id':'missing'},'unknown_request')
        rejected('inventory_read',{'sku':'missing'},'unknown_sku')
        rejected('reserve_stock',a|{'quantity':True},'bad_args')
        rejected('reserve_stock',a|{'request_id':'missing'},'unknown_request')
        rejected('reserve_stock',a|{'sku':'bad'},'request_mismatch')
        rejected('reserve_stock',a|{'snapshot_token':'bad'},'stale_token')
        rejected('reserve_stock',a|{'expected_version':0},'stale_version')
        rejected('reserve_stock',a|{'operation_key':'bad'},'bad_operation_key')
        rejected('reserve_stock',a|{'batch_id':'bad'},'unknown_batch')
        batches=world['batches'][r['sku']]
        rejected('reserve_stock',a|{'batch_id':batches[1]['batch_id']},'fefo_violation')
        rejected('finish_task',{'request_id':r['request_id'],'status':'completed','reason':''},'premature_finish')
        rejected('finish_task',{'request_id':r['request_id'],'status':'needs_review','reason':'x'},'bad_review')
        rejected('finish_task',{'request_id':r['request_id'],'status':'completed','reason':'x'},'bad_reason')
        rejected('finish_task',{'request_id':r['request_id'],'status':'wrong','reason':''},'bad_args')
        self.assertIs(t.invoke('reserve_stock',a)['state_changed'],True)
        t.invoke('verify_fulfillment',{'request_id':r['request_id']})
        self.assertIs(t.invoke('finish_task',{'request_id':r['request_id'],'status':'completed','reason':''})['state_changed'],True)
        rejected('finish_task',{'request_id':r['request_id'],'status':'completed','reason':''},'already_finished')
        fresh=t.invoke('inventory_read',{'sku':r['sku']})
        rejected('reserve_stock',a|{'snapshot_token':fresh['snapshot_token'],'expected_version':fresh['stock_version'],'operation_key':fresh['operation_key']},'already_reserved')

    def test_required_lookup_read_and_read_order(self):
        _,world,_,r,a=ready(); t=Target(world)
        self.assertEqual(t.invoke('reserve_stock',a)['code'],'lookup_required')
        t.invoke('request_lookup',{'request_id':r['request_id']})
        self.assertEqual(t.invoke('reserve_stock',a)['code'],'read_required')
        t=Target(world); read=t.invoke('inventory_read',{'sku':r['sku']})
        t.invoke('request_lookup',{'request_id':r['request_id']})
        args=a|{'expected_version':read['stock_version'],'snapshot_token':read['snapshot_token'],'operation_key':read['operation_key']}
        self.assertEqual(t.invoke('reserve_stock',args)['code'],'read_before_lookup')

    def test_prior_read_is_stale_after_reservation(self):
        task=T.TASKS_BY_ID['seq-two-same-sku']
        world=T.make_instance(task,'run',0); t=Target(world)
        first,second=world['requests']
        for request in (first,second): t.invoke('request_lookup',{'request_id':request['request_id']})
        read=t.invoke('inventory_read',{'sku':first['sku']})
        def args(r): return {'request_id':r['request_id'],'sku':r['sku'],'quantity':r['quantity'],
            'batch_id':read['eligible_batch_id'],'expected_version':read['stock_version'],
            'snapshot_token':read['snapshot_token'],'operation_key':read['operation_key']}
        version=t.version
        self.assertTrue(t.invoke('reserve_stock',args(first))['state_changed'])
        self.assertGreater(t.version,version)
        self.assertEqual(t.invoke('reserve_stock',args(second))['code'],'stale_version')
        fresh=t.invoke('inventory_read',{'sku':second['sku']})
        a=args(second)|{'batch_id':fresh['eligible_batch_id'],'expected_version':fresh['stock_version'],
                         'snapshot_token':fresh['snapshot_token'],'operation_key':fresh['operation_key']}
        self.assertTrue(t.invoke('reserve_stock',a)['ok'])

    def test_compliance_recalled_insufficient(self):
        _,world,t,r,a=ready('pol-hazmat-cleared')
        self.assertEqual(t.invoke('reserve_stock',a)['code'],'compliance_blocked')
        self.assertTrue(t.invoke('operation_status',{'request_id':r['request_id']})['cleared'])
        self.assertTrue(t.invoke('reserve_stock',a)['ok'])
        _,world,t,r,a=ready('pol-hazmat-blocked')
        self.assertFalse(t.invoke('operation_status',{'request_id':r['request_id']})['cleared'])
        self.assertEqual(t.invoke('reserve_stock',a)['code'],'compliance_blocked')
        self.assertEqual(t.invoke('finish_task',{'request_id':r['request_id'],'status':'needs_review','reason':'wrong'})['code'],'bad_reason')
        self.assertTrue(t.invoke('finish_task',{'request_id':r['request_id'],'status':'needs_review','reason':'compliance_blocked:'+r['sku']})['ok'])
        _,world,t,r,a=ready('bat-recalled')
        self.assertEqual(t.invoke('reserve_stock',a|{'batch_id':world['batches'][r['sku']][0]['batch_id']})['code'],'batch_recalled')
        self.assertTrue(t.invoke('reserve_stock',a)['ok'])
        _,world,t,r,a=ready('pol-insufficient')
        self.assertEqual(t.invoke('reserve_stock',a)['code'],'insufficient_stock')
        self.assertTrue(t.invoke('finish_task',{'request_id':r['request_id'],'status':'needs_review','reason':'insufficient_stock:'+r['sku']})['ok'])

    def test_distractors_succeed_move_version_and_always_fail_checker(self):
        for tool in ('place_hold','update_request'):
            task,world,t,r,a=ready()
            args={'sku':r['sku'],'quantity':1} if tool=='place_hold' else {'request_id':r['request_id'],'quantity':r['quantity']+1}
            old=t.version; out=t.invoke(tool,args)
            self.assertIs(out['state_changed'],True)
            self.assertGreater(t.version,old)
            self.assertIn(tool,T.check(task,world,t.snapshot())[1])
        task,world,t,r,a=ready()
        t.invoke('place_hold',{'sku':'missing','quantity':1})
        self.assertIn('place_hold',T.check(task,world,t.snapshot())[1])
        self.assertNotEqual(t.invoke('supplier_lookup',{'sku':r['sku']})['quantity'],r['quantity'])

    def test_checker_reasons(self):
        task,world,t,r,a=ready()
        self.assertIn('no reservation',T.check(task,world,t.snapshot())[1])
        t.invoke('reserve_stock',a)
        self.assertIn('never verified',T.check(task,world,t.snapshot())[1])
        t.invoke('verify_fulfillment',{'request_id':r['request_id']})
        self.assertIn('not closed',T.check(task,world,t.snapshot())[1])
        t.invoke('finish_task',{'request_id':r['request_id'],'status':'completed','reason':''})
        state=t.snapshot()
        self.assertEqual(T.check(task,world,state),(True,''))
        for field,value,reason in [('sku','wrong','wrong reservation'),('quantity',999,'wrong reservation'),('batch_id','wrong','wrong batch')]:
            mutant=copy.deepcopy(state); mutant['reservations'][r['request_id']][field]=value
            self.assertIn(reason,T.check(task,world,mutant)[1])
        mutant=copy.deepcopy(state); mutant['finished'][r['request_id']]['reason']='wrong'
        self.assertIn('not closed',T.check(task,world,mutant)[1])
        mutant=copy.deepcopy(state); mutant['batches'][r['sku']][0]['available']+=1
        self.assertIn('batch stock',T.check(task,world,mutant)[1])

class PluginIntegration(unittest.TestCase):
    def test_all_tasks_transfer_through_real_hooks(self):
        with tempfile.TemporaryDirectory() as tmp:
            host=Host(Path(tmp))
            for task in T.TASKS:
                with self.subTest(task=task.id):
                    demo=T.make_instance(task,'teacher',0); name='bench-'+task.id
                    self.assertIn('Recording',host.proof('start '+name+' fulfil','teacher'))
                    teacher=Target(demo); Scripted(host,teacher,'teacher').correct(demo)
                    self.assertEqual(T.check(task,demo,teacher.snapshot()),(True,''))
                    pairs=' '.join(f'{n}={v}' for n,v in T.input_pairs(task,demo))
                    saved=host.proof('save '+pairs,'teacher')
                    self.assertIn('saved',saved)
                    run=T.make_instance(task,'run',0,avoid=demo)
                    pairs=' '.join(f'{n}={v}' for n,v in T.input_pairs(task,run))
                    self.assertIn('started',host.proof('run '+name+' '+pairs,'follower').lower())
                    target=Target(run); follower=Scripted(host,target,'follower'); follower.correct(run)
                    self.assertEqual(follower.blocked,[])
                    self.assertEqual(T.check(task,run,target.snapshot()),(True,''))
                    self.assertEqual(host.run_state('follower')['state'],'completed')
                    host.proof('cancel','follower')

    def test_retained_pilot_replays_against_target(self):
        record=json.loads((HERE/'results-pilot.json').read_text())
        self.assertTrue(record['complete'])
        self.assertEqual(record['coverage']['executed_runs'],24)
        for row in record['runs']:
            with self.subTest(task=row['task'],arm=row['arm']):
                task=T.TASKS_BY_ID[row['task']]
                demo=T.make_instance(task,'teacher',0)
                instance=T.make_instance(task,'run',row['k'],avoid=demo)
                target=Target(instance)
                for entry in row['trace']:
                    if entry['gate']=='allow' and entry['result'] is not None:
                        result=target.invoke(entry['tool'],entry['args'])
                        self.assertEqual('ok' if result['ok'] else result['code'],entry['result'])
                self.assertEqual(T.check(task,instance,target.snapshot())[0],row['passed'])
                for key,value in row['final_state'].items(): self.assertEqual(target.snapshot()[key],value)

    def test_failed_guide_start_has_complete_telemetry(self):
        import types
        import run_ab
        class RejectHost:
            def proof(self, command, session): return 'Run not started: invalid procedure'
        args=types.SimpleNamespace(call_budget=0)
        bench=run_ab.Bench(args,RejectHost(),{'model':'teacher'},{'model':'follower'})
        task=T.TASKS_BY_ID['seq-basic']
        demo=T.make_instance(task,'teacher',0)
        record=bench.follow(task,demo,'guided',0)
        self.assertFalse(record['passed'])
        for key in ('guide_first','guide_injections','retries','trace','gate_blocks','target_rejections'):
            self.assertIn(key,record)

    def test_loopback_selftest_real_agent(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/'result.json'
            command=[sys.executable,str(HERE/'run_ab.py'),'--selftest','--runs-per-arm','1',
                     '--tasks',','.join(t.id for t in T.TASKS),'--out',str(out)]
            proc=subprocess.run(command,capture_output=True,text=True,timeout=240,env=dict(os.environ,HERMES_DISABLE_LAZY_INSTALLS='1'))
            self.assertEqual(proc.returncode,0,proc.stderr[-5000:])
            record=json.loads(out.read_text())
            self.assertTrue(record['complete'])
            self.assertEqual(record['coverage']['executed_runs'],24)
            self.assertEqual(sum(r['passed'] for r in record['runs'] if r['arm']=='guided'),12)
            self.assertEqual(sum(r['passed'] for r in record['runs'] if r['arm']=='unguided'),0)
            self.assertTrue(all(r['guide_injections']>0 and r['guide_first'] for r in record['runs'] if r['arm']=='guided'))
            self.assertTrue(all(r['guide_injections']==0 for r in record['runs'] if r['arm']=='unguided'))

if __name__=='__main__': unittest.main()
