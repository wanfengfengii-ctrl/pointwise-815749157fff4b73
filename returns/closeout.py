"""Shift closeout.

Ordinary deliveries keep their historical shape and order.  A linked group
contributes one ``a`` entry in A's booth shift and one ``b`` entry in the shift
where B actually collected.  Within the same shift A is listed before B, and
each physical handover is counted once.
"""
import json

from claims.lookup import lookup_claim
from intake.custody import list_custody_entries
from linked.model import delivered_item_ids
from returns.ledger import get_shift, list_shift_deliveries
from returns.receipts import make_return_receipt
from service_io import Problem


def _linked_item(link, role):
    if role == 'a':
        paths = json.loads(link['a_paths'])
        item_id = link['a_item_id']
        receipt = json.loads(link['a_receipt'])
        claim_id = link['a_claim_id']
    else:
        paths = json.loads(link['b_paths'])
        item_id = link['b_item_id']
        receipt = json.loads(link['b_receipt'])
        claim_id = link['b_claim_id']
    return {
        'link_id': link['link_id'],
        'role': role,
        'claim': {'claim_id': claim_id, 'item_id': item_id,
                  'path_id': paths.get(item_id)},
        'receipt': receipt,
    }


def closeout(db, shift_id):
    if get_shift(db, shift_id) is None:
        raise Problem(404, 'unknown_shift')
    deliveries = []
    for row in list_shift_deliveries(db, shift_id):
        if row.get('link_id') is None:
            deliveries.append({'claim': lookup_claim(db, row['claim_id']),
                               'receipt': make_return_receipt(row)})
    for row in db.execute('SELECT * FROM linked_claims ORDER BY rowid'):
        link = dict(row)
        if link['a_confirmed'] and link['booth_shift_id'] == shift_id:
            deliveries.append(_linked_item(link, 'a'))
        if link['b_return_id'] is not None and link['b_shift_id'] == shift_id:
            deliveries.append(_linked_item(link, 'b'))
    delivered = delivered_item_ids(db)
    still_held = [entry for entry in list_custody_entries(db) if entry['item_id'] not in delivered]
    return {'shift_id': shift_id, 'deliveries': deliveries, 'still_held': still_held}
