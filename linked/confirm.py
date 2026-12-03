"""Desk-side confirmation of A's booth delivery.

The confirm request only carries a return id; it is used to look the receipt
up at the booth.  The desk checks that the receipt belongs to this group's
ticket and A claim before recording it.
"""
import json

from linked.model import get_linked
from service_io import Accepted, LinkUnavailable, Problem, require_text, segment

PENDING = {'status': 'pending'}


def _validate(link, receipt):
    if not isinstance(receipt, dict) or receipt.get('status') != 'delivered':
        raise Problem(404, 'unknown_a_return')
    body = receipt.get('receipt')
    if not isinstance(body, dict):
        raise Problem(404, 'unknown_a_return')
    if (body.get('link_id') != link['link_id']
            or body.get('claim_id') != link['a_claim_id']
            or body.get('a_ticket_id') != link['a_ticket_id']):
        raise Problem(409, 'return_mismatch')
    if body.get('item_id') not in json.loads(link['a_choices']) or not body.get('return_id'):
        raise Problem(409, 'return_mismatch')
    return body


def _replay(link, return_id):
    if link['a_return_id'] != return_id:
        raise Problem(409, 'return_mismatch')
    return {'status': 'confirmed', 'receipt': json.loads(link['a_receipt'])}


def confirm_link(db, link_id, return_id, transport):
    link_id = require_text(link_id, 'invalid_link_id')
    return_id = require_text(return_id, 'invalid_return_id')
    link = get_linked(db, link_id)
    if link is None:
        raise Problem(404, 'unknown_link')
    if link['a_confirmed']:
        return _replay(link, return_id)
    try:
        receipt = transport.request('GET', '/booth-returns/' + segment(return_id))
    except LinkUnavailable:
        raise Accepted(dict(PENDING))
    except Problem as error:
        if error.status == 404:
            # The booth has no receipt for this number yet; the desk stays pending.
            raise Accepted(dict(PENDING))
        raise
    body = _validate(link, receipt)
    if body['return_id'] != return_id:
        raise Problem(409, 'return_mismatch')
    db.execute(
        'UPDATE linked_claims SET a_return_id = ?, a_item_id = ?, a_receipt = ?, a_confirmed = 1, '
        "complete = CASE WHEN b_return_id IS NOT NULL THEN 1 ELSE complete END WHERE link_id = ?",
        (body['return_id'], body['item_id'],
         json.dumps(body, ensure_ascii=False, sort_keys=True), link['link_id']),
    )
    updated = get_linked(db, link_id)
    return {'status': 'confirmed', 'receipt': json.loads(updated['a_receipt'])}
