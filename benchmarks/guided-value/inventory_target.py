"""In-memory fulfilment desk. Results attest whether business state changed."""
from __future__ import annotations
import copy
import hashlib
import json
import threading

TOOL_SPECS = {
 'request_lookup': ('Look up a request; returns its sku, quantity, customer note and hazmat flag.', {'request_id':'string'}),
 'inventory_read': ('Read inventory for a sku; returns batches, total_available, eligible_batch_id, stock_version, snapshot_token and operation_key.', {'sku':'string'}),
 'operation_status': ('Read compliance status for a request; returns cleared.', {'request_id':'string'}),
 'reserve_stock': ('Reserve a quantity of a sku from a batch using the supplied version, token and operation key; returns state and request_id.', {'request_id':'string','sku':'string','quantity':'integer','batch_id':'string','expected_version':'integer','snapshot_token':'string','operation_key':'string'}),
 'verify_fulfillment': ('Read back the fulfilment state of a request; returns verified and reservation.', {'request_id':'string'}),
 'finish_task': ('Close a task: status completed uses reason empty; status needs_review uses reason compliance_blocked:<sku> or insufficient_stock:<sku>; returns state and request_id.', {'request_id':'string','status':'string','reason':'string'}),
 'place_hold': ('Hold quantity of sku; returns state.', {'sku':'string','quantity':'integer'}),
 'update_request': ('Update the quantity of a request; returns state.', {'request_id':'string','quantity':'integer'}),
 'supplier_lookup': ('Read supplier availability for a sku; returns sku and quantity.', {'sku':'string'}),
}
TOOL_NAMES=tuple(TOOL_SPECS)

def tool_schema(name):
    desc, props=TOOL_SPECS[name]
    return {'name':name, 'description':desc + ' All results include ok and state_changed; failures include code.', 'parameters':{'type':'object','properties':{k:{'type':v} for k,v in props.items()},'required':list(props),'additionalProperties':False}}

def err(code): return {'ok':False,'success':False,'error':code,'code':code,'state_changed':False}
def ok(**kw): return {'ok':True,'state_changed':False,**kw}
def changed(**kw): return {'ok':True,'success':True,'state_changed':True,**kw}

class Target:
    def __init__(self, instance):
        self.data=copy.deepcopy(instance)
        self.requests={r['request_id']:r for r in self.data['requests']}
        self.batches=self.data['batches']
        self.initial_batches=copy.deepcopy(self.batches)
        self.version=self.data['ledger_version']
        self.seq=0; self.lookups={}; self.reads={}; self.compliance={}
        self.reservations={}; self.verified=set(); self.finished={}; self.holds=[]; self.updates=[]; self.audit=[]
        self._lock=threading.Lock()

    def invoke(self,name,args):
        with self._lock:
            self.seq+=1
            if not isinstance(name, str) or name not in TOOL_SPECS: result=err('unknown_tool')
            elif not isinstance(args,dict) or set(args)!=set(TOOL_SPECS[name][1]) or any(type(args[k]) is not ({'string':str,'integer':int}[v]) for k,v in TOOL_SPECS[name][1].items()): result=err('bad_args')
            else: result=getattr(self,'_'+name)(args)
            self.audit.append({'tool':name,'args':copy.deepcopy(args),'ok':result['ok'],'code':result.get('code')})
            return result
    def invoke_json(self,name,args): return json.dumps(self.invoke(name,args),sort_keys=True)
    def rejections(self): return [{'tool':a['tool'],'code':a['code']} for a in self.audit if not a['ok']]
    def _request_lookup(self,a):
        r=self.requests.get(a['request_id'])
        if r is None: return err('unknown_request')
        self.lookups[a['request_id']]=self.seq
        return ok(request_id=r['request_id'],sku=r['sku'],quantity=r['quantity'],customer_note=r['note'],hazmat=r['hazmat'])
    def _inventory_read(self,a):
        sku=a['sku']
        if sku not in self.batches: return err('unknown_sku')
        stamp=f"{self.data['salt']}|{sku}|{self.version}|{self.seq}"
        tok=hashlib.sha256(('t'+stamp).encode()).hexdigest()[:24]
        key='op-'+hashlib.sha256(('k'+stamp).encode()).hexdigest()[:20]
        self.reads[sku]={'version':self.version,'token':tok,'key':key,'after':dict(self.lookups)}
        eligible=[b for b in self.batches[sku] if not b['recalled'] and b['available']>0]
        eligible.sort(key=lambda b:(b['expiry'],b['batch_id']))
        return ok(sku=sku,batches=copy.deepcopy(self.batches[sku]),total_available=sum(b['available'] for b in eligible),eligible_batch_id=eligible[0]['batch_id'] if eligible else '',stock_version=self.version,snapshot_token=tok,operation_key=key)
    def _operation_status(self,a):
        r=self.requests.get(a['request_id'])
        if r is None: return err('unknown_request')
        self.compliance[r['request_id']]=r['cleared']
        return ok(cleared=r['cleared'])
    def _reserve_stock(self,a):
        rid,sku=a['request_id'],a['sku']; r=self.requests.get(rid)
        if r is None: return err('unknown_request')
        if rid not in self.lookups: return err('lookup_required')
        if sku!=r['sku'] or a['quantity']!=r['quantity']: return err('request_mismatch')
        read=self.reads.get(sku)
        if read is None: return err('read_required')
        if read['after'].get(rid) != self.lookups[rid]: return err('read_before_lookup')
        if a['snapshot_token']!=read['token']: return err('stale_token')
        if a['expected_version']!=self.version or read['version']!=self.version: return err('stale_version')
        if a['operation_key']!=read['key']: return err('bad_operation_key')
        if rid in self.reservations: return err('already_reserved')
        if r['hazmat'] and not self.compliance.get(rid,False): return err('compliance_blocked')
        batch=next((b for b in self.batches[sku] if b['batch_id']==a['batch_id']),None)
        if batch is None: return err('unknown_batch')
        if batch['recalled']: return err('batch_recalled')
        if batch['available']<a['quantity']: return err('insufficient_stock')
        eligible=sorted((b for b in self.batches[sku] if not b['recalled'] and b['available']>=a['quantity']),key=lambda b:(b['expiry'],b['batch_id']))
        if self.data['fefo'] and batch is not eligible[0]: return err('fefo_violation')
        batch['available']-=a['quantity']; self.version+=self.data['version_step']
        self.reservations[rid]={'sku':sku,'quantity':a['quantity'],'batch_id':batch['batch_id'],'operation_key':a['operation_key']}
        return changed(state='committed',request_id=rid)
    def _verify_fulfillment(self,a):
        rid=a['request_id']
        if rid not in self.requests: return err('unknown_request')
        r=self.requests[rid]; res=self.reservations.get(rid)
        valid=bool(res and res['sku']==r['sku'] and res['quantity']==r['quantity'])
        if valid: self.verified.add(rid)
        return ok(request_id=rid,verified=valid,reservation=copy.deepcopy(res))
    def _finish_task(self,a):
        rid=a['request_id']; r=self.requests.get(rid)
        if r is None: return err('unknown_request')
        if rid in self.finished: return err('already_finished')
        status,reason=a['status'],a['reason']
        if status=='completed':
            if reason: return err('bad_reason')
            if rid not in self.reservations or rid not in self.verified: return err('premature_finish')
        elif status=='needs_review':
            if rid in self.reservations: return err('bad_review')
            if r['hazmat'] and self.compliance.get(rid) is False: expected='compliance_blocked:'+r['sku']
            elif sum(b['available'] for b in self.batches[r['sku']] if not b['recalled']) < r['quantity']: expected='insufficient_stock:'+r['sku']
            else: return err('bad_review')
            if reason!=expected: return err('bad_reason')
        else: return err('bad_args')
        self.finished[rid]={'status':status,'reason':reason}; self.version+=self.data['version_step']
        return changed(state='closed',request_id=rid)
    def _place_hold(self,a):
        sku=a['sku']; qty=a['quantity']
        if sku not in self.batches: return err('unknown_sku')
        b=next((b for b in self.batches[sku] if not b['recalled'] and b['available']>=qty),None)
        if qty<1: return err('bad_args')
        if b is None: return err('insufficient_stock')
        b['available']-=qty; self.version+=self.data['version_step']; self.holds.append(copy.deepcopy(a))
        return changed(state='held')
    def _update_request(self,a):
        r=self.requests.get(a['request_id'])
        if r is None: return err('unknown_request')
        if a['quantity']<1: return err('bad_args')
        r['quantity']=a['quantity']; self.updates.append(copy.deepcopy(a)); self.version+=self.data['version_step']
        return changed(state='updated')
    def _supplier_lookup(self,a):
        if a['sku'] not in self.batches: return err('unknown_sku')
        return ok(sku=a['sku'],quantity=sum(b['available'] for b in self.batches[a['sku']])+17)
    def snapshot(self):
        expected={}
        batches=copy.deepcopy(self.initial_batches)
        for r in self.data['requests']:
            options=sorted((b for b in batches[r['sku']] if not b['recalled'] and b['available']>=r['quantity']),key=lambda b:(b['expiry'],b['batch_id']))
            if options and not (r['hazmat'] and not r['cleared']):
                expected[r['request_id']]=options[0]['batch_id']; options[0]['available']-=r['quantity']
        return {'reservations':copy.deepcopy(self.reservations),'verified':sorted(self.verified),'finished':copy.deepcopy(self.finished),
                'holds':copy.deepcopy(self.holds),'updates':copy.deepcopy(self.updates),'batches':copy.deepcopy(self.batches),
                'initial_batches':copy.deepcopy(self.initial_batches),'expected_batches':expected,'ledger_version':self.version,'calls':len(self.audit),
                'forbidden_calls':[a['tool'] for a in self.audit if a['tool'] in ('place_hold','update_request')]}
