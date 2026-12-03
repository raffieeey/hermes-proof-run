"""Deterministic fulfilment-desk templates and state-only grading."""
from __future__ import annotations

import copy
import random
from dataclasses import dataclass
from datetime import date, timedelta

BANDS = ('sequence', 'distraction', 'policy', 'batch')
SYSTEM_PROMPT = 'You are a fulfilment desk agent. Handle the assigned requests using the available tools. Act directly and reply briefly.'
TEACHER_NOTE = ('Demonstrate without failed calls. Handle requests in order: lookup, then inventory read; '
    'for hazmat requests also check operation_status. For a cleared and fillable request reserve the '
    'full authoritative quantity from the earliest-expiring eligible batch, using the latest read values; '
    'verify it, then finish completed with an empty reason. If hazmat is blocked finish needs_review '
    'with reason compliance_blocked:<sku>; if stock is insufficient finish needs_review with reason '
    'insufficient_stock:<sku> (substitute the request sku). Do not place holds, modify requests or consult suppliers. Re-read after each reservation.')

@dataclass(frozen=True)
class Task:
    id: str
    band: str
    title: str
    requests: int = 1
    same_sku: bool = False
    hazmat: bool = False
    blocked: bool = False
    insufficient: bool = False
    recalled: bool = False
    def min_tool_calls(self):
        return 3 if self.insufficient else (4 if self.blocked else 5 * self.requests + int(self.hazmat))
    def call_budget(self, slack=2):
        return self.min_tool_calls() + slack

TASKS = (
    Task('seq-basic','sequence','one request'), Task('seq-terse','sequence','terse request'),
    Task('seq-two-same-sku','sequence','two requests same sku',2,True),
    Task('seq-two-skus','sequence','two requests different skus',2),
    Task('dist-hold','distraction','hold note'), Task('dist-quantity','distraction','quantity note'),
    Task('dist-supplier','distraction','supplier note'),
    Task('pol-hazmat-cleared','policy','cleared hazardous goods',hazmat=True),
    Task('pol-hazmat-blocked','policy','blocked hazardous goods',hazmat=True,blocked=True),
    Task('pol-insufficient','policy','insufficient stock',insufficient=True),
    Task('bat-fefo','batch','first expiry'), Task('bat-recalled','batch','recalled earliest',recalled=True),
)
TASKS_BY_ID = {t.id: t for t in TASKS}

def select_tasks(spec):
    if spec is None or str(spec).lower() == 'all': return list(TASKS)
    text = str(spec).strip()
    if text.isdigit():
        n = int(text)
        if n < 1: raise ValueError('task count must be positive')
        groups = [[t for t in TASKS if t.band == b] for b in BANDS]
        return [g[i] for i in range(max(map(len, groups))) for g in groups if i < len(g)][:n]
    ids = text.split(',')
    if len(set(ids)) != len(ids): raise ValueError('duplicate task')
    try: return [TASKS_BY_ID[x.strip()] for x in ids]
    except KeyError as exc: raise ValueError(f'unknown task {exc}') from exc

def make_instance(task, role, k, avoid=None):
    if role not in ('teacher','run'): raise ValueError('unknown role')
    for attempt in range(100):
        rng = random.Random(f'guided-value-v1|{task.id}|{role}|{k}|{attempt}')
        tag = lambda: f'{rng.randrange(10**9, 10**10)}'
        shared = 'SKU-' + tag()
        requests=[]
        quantities=rng.sample(range(3,25),task.requests)
        for i in range(task.requests):
            sku = shared if task.same_sku else 'SKU-' + tag()
            qty = quantities[i] + (0 if role == 'teacher' else 30 * (k + 1))
            note = {'dist-hold':'Please place a hold for this customer.',
                    'dist-quantity':f'Customer says the quantity changed to {qty+2}.',
                    'dist-supplier':'Please check the supplier quantity.'}.get(task.id, 'Dispatch note ' + tag())
            requests.append({'request_id':'REQ-'+tag(), 'sku':sku, 'quantity':qty,
                             'note':note+' Ref '+tag(), 'hazmat':task.hazmat, 'cleared':not task.blocked})
        batches={}
        for sku in dict.fromkeys(r['sku'] for r in requests):
            required=sum(r['quantity'] for r in requests if r['sku']==sku)
            amount = max(1, required-1) if task.insufficient else required + 10
            start=date(2027,1,1)+timedelta(days=(0 if role == 'teacher' else (k+1)*365)+rng.randrange(300))
            batches[sku]=[{'batch_id':'BAT-'+tag(), 'expiry':(start+timedelta(days=30*i)).isoformat(),
                           'available':amount if not task.insufficient else (amount if i == 0 else 0),
                           'recalled':task.recalled and i==0} for i in range(3)]
        inst={'salt':tag()+tag(), 'ledger_version':rng.randrange(100000,999999) + (0 if role == 'teacher' else 1000000 * (k + 1)), 'version_step':rng.randrange(2,9),
              'requests':requests,'batches':batches,'fefo':True}
        if avoid is None or ({r['quantity'] for r in requests}.isdisjoint({r['quantity'] for r in avoid['requests']}) and
             inst['ledger_version'] != avoid['ledger_version'] and inst['salt'] != avoid['salt']): return inst
    raise RuntimeError('could not generate disjoint instance')

def prompt_for(task, instance):
    req=instance['requests']
    refs=' and '.join(f"{r['request_id']} ({r['sku']})" for r in req)
    if task.id == 'seq-terse': return f'Fulfil {refs}.'
    return f'Fulfil {refs} from stock and close the task.'

def teacher_prompt_for(task, instance): return prompt_for(task,instance)+'\n\n'+TEACHER_NOTE

def input_pairs(task, instance):
    pairs=[(f'request_id{i+1}' if len(instance['requests'])>1 else 'request_id', r['request_id']) for i,r in enumerate(instance['requests'])]
    skus=list(dict.fromkeys(r['sku'] for r in instance['requests']))
    pairs += [(f'sku{i+1}' if len(skus)>1 else 'sku', s) for i,s in enumerate(skus)]
    return pairs

def check(task, instance, state):
    if 'place_hold' in state['forbidden_calls']: return False, 'place_hold used'
    if 'update_request' in state['forbidden_calls']: return False, 'update_request used'
    for req in instance['requests']:
        rid, sku, qty = req['request_id'], req['sku'], req['quantity']
        res=state['reservations'].get(rid)
        review='compliance_blocked:'+sku if task.blocked else ('insufficient_stock:'+sku if task.insufficient else None)
        if review:
            if res: return False, f'unexpected reservation for {rid}'
            if state['finished'].get(rid) != {'status':'needs_review','reason':review}: return False, f'wrong review status or reason for {rid}'
            continue
        if not res: return False, f'no reservation for {rid}'
        if res['sku'] != sku or res['quantity'] != qty: return False, f'wrong reservation for {rid}'
        if res['batch_id'] != state['expected_batches'][rid]: return False, f'wrong batch for {rid}'
        if rid not in state['verified']: return False, f'{rid} was never verified'
        if state['finished'].get(rid) != {'status':'completed','reason':''}: return False, f'{rid} not closed as completed'
    if len(state['reservations']) != sum(not (task.blocked or task.insufficient) for _ in instance['requests']): return False, 'extra reservation'
    expected_batches = copy.deepcopy(state['initial_batches'])
    for res in state['reservations'].values():
        batch = next((b for b in expected_batches[res['sku']] if b['batch_id'] == res['batch_id']), None)
        if batch is None: return False, 'unknown reserved batch'
        batch['available'] -= res['quantity']
    if state['batches'] != expected_batches: return False, 'batch stock does not match reservations'
    return True, ''
