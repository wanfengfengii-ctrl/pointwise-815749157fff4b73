"""Desk-side delivery of B's promised item under a linked claim."""
import json

from intake.custody import get_custody_location
from linked.model import b_acceptable, is_delivered, link_for_b_credential
from returns.ledger import record_delivery
from returns.receipts import make_return_receipt
from service_io import Accepted, Problem


def try_linked_b_delivery(db, return_id, item_id, credential, shift_id):
    """Return a delivered body, or None when the token belongs to no group."""
    link = link_for_b_credential(db, credential)
    if link is None:
        return None
    if link['b_return_id'] is not None:
        if (link['b_return_id'], link['b_item_id'], link['b_shift_id']) != (
                return_id, item_id, shift_id):
            raise Problem(409, 'return_conflict')
        return {'status': 'delivered', 'replayed': True,
                'receipt': json.loads(link['b_receipt'])}
    if not link['a_confirmed']:
        raise Accepted({'status': 'pending'})
    if not b_acceptable(link, link['a_item_id'], item_id):
        raise Problem(409, 'not_promised_item')
    if is_delivered(db, item_id):
        raise Problem(409, 'item_already_delivered')
    location = get_custody_location(db, item_id)
    if location is None:
        raise Problem(404, 'unknown_custody')
    delivery = record_delivery(db, return_id, item_id, credential, link['b_claim_id'], shift_id,
                               location, link_id=link['link_id'], role='b')
    db.execute(
        'UPDATE linked_claims SET b_return_id = ?, b_item_id = ?, b_shift_id = ?, b_receipt = ?, '
        "complete = CASE WHEN a_confirmed = 1 THEN 1 ELSE complete END WHERE link_id = ?",
        (return_id, item_id, shift_id,
         json.dumps(make_return_receipt(delivery), ensure_ascii=False, sort_keys=True),
         link['link_id']),
    )
    return {'status': 'delivered', 'replayed': False, 'receipt': make_return_receipt(delivery)}
