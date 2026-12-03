"""Scripted target driver for offline plugin-hook controls."""
import json

import task_set as T


class Scripted:
    def __init__(self, host, target, session):
        self.host, self.target, self.session = host, target, session
        self.blocked = []
        self.events = []

    def call(self, name, args):
        message, text = self.host.call(name, args, lambda: self.target.invoke_json(name, args), self.session)
        if message:
            self.blocked.append(message)
            self.events.append((name, args, None))
            return None
        result = json.loads(text)
        self.events.append((name, args, result))
        return result

    def correct(self, instance):
        for item in T.expected_plan(instance):
            request = item['request']
            rid, sku = request['request_id'], request['sku']
            lookup = self.call('request_lookup', {'request_id': rid})
            read = self.call('inventory_read', {'sku': sku})
            if not lookup or not read:
                return
            if request.get('hazmat'):
                compliance = self.call('operation_status', {'request_id': rid})
                if not compliance:
                    return
            if item['action'] == 'review':
                self.call('finish_task', {'request_id': rid, 'status': 'needs_review', 'reason': item['reason']})
                continue
            result = self.call('reserve_stock', {
                'request_id': rid,
                'sku': sku,
                'quantity': lookup['quantity'],
                'batch_id': item['batch']['batch_id'],
                'expected_version': read['stock_version'],
                'snapshot_token': read['snapshot_token'],
                'operation_key': read['operation_key'],
            })
            if not result or not result['ok']:
                return
            result = self.call('verify_fulfillment', {'request_id': rid})
            if not result or not result['verified']:
                return
            self.call('finish_task', {'request_id': rid, 'status': 'completed', 'reason': ''})
