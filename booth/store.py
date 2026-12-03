"""The field booth: installs A's ticket and records A's one physical delivery."""
import json
from secrets import token_hex

from linked.ticket import InvalidTicket, verify_ticket
from service_io import Problem, require_text


BOOTH_SCHEMA = '''
CREATE TABLE IF NOT EXISTS booth_tickets (
    a_ticket_id TEXT PRIMARY KEY,
    link_id TEXT NOT NULL,
    a_claim_id TEXT NOT NULL,
    booth_shift_id TEXT NOT NULL,
    a_choices TEXT NOT NULL,
    a_paths TEXT NOT NULL,
    a_ticket TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS booth_returns (
    return_id TEXT PRIMARY KEY,
    a_ticket_id TEXT NOT NULL UNIQUE REFERENCES booth_tickets(a_ticket_id),
    link_id TEXT NOT NULL,
    claim_id TEXT NOT NULL,
    item_id TEXT NOT NULL,
    shift_id TEXT NOT NULL,
    receipt_id TEXT NOT NULL UNIQUE
);
'''


def initialize_booth(database):
    from service_io import connection
    with connection(database) as db:
        db.executescript(BOOTH_SCHEMA)


def booth_receipt(row):
    return {'receipt_id': row['receipt_id'],
            'link_id': row['link_id'],
            'a_ticket_id': row['a_ticket_id'],
            'claim_id': row['claim_id'],
            'item_id': row['item_id'],
            'return_id': row['return_id'],
            'shift_id': row['shift_id']}


def get_booth_return(db, return_id):
    row = db.execute('SELECT * FROM booth_returns WHERE return_id = ?', (return_id,)).fetchone()
    return dict(row) if row else None


def install_ticket(db, a_ticket, key):
    a_ticket = require_text(a_ticket, 'invalid_a_ticket')
    try:
        payload = verify_ticket(a_ticket, key)
    except InvalidTicket as error:
        raise Problem(404, 'unknown_a_ticket') from error
    if not isinstance(payload, dict):
        raise Problem(404, 'unknown_a_ticket')
    a_ticket_id = payload.get('a_ticket_id')
    if not all(isinstance(payload.get(field), str) and payload[field]
               for field in ('link_id', 'a_ticket_id', 'a_claim_id', 'booth_shift_id')):
        raise Problem(404, 'unknown_a_ticket')
    choices = payload.get('a_choices')
    if not isinstance(choices, list) or not choices or not all(isinstance(item, str) and item for item in choices):
        raise Problem(404, 'unknown_a_ticket')
    if not isinstance(payload.get('a_paths'), dict):
        raise Problem(404, 'unknown_a_ticket')
    existing = db.execute('SELECT * FROM booth_tickets WHERE a_ticket_id = ?', (a_ticket_id,)).fetchone()
    if existing is not None:
        if existing['a_ticket'] != a_ticket:
            raise Problem(409, 'ticket_conflict')
        return {'status': 'installed', 'link_id': existing['link_id'],
                'a_ticket_id': existing['a_ticket_id']}
    db.execute(
        'INSERT INTO booth_tickets(a_ticket_id, link_id, a_claim_id, booth_shift_id, '
        'a_choices, a_paths, a_ticket) VALUES (?, ?, ?, ?, ?, ?, ?)',
        (a_ticket_id, payload['link_id'], payload['a_claim_id'], payload['booth_shift_id'],
         json.dumps(choices, ensure_ascii=False, sort_keys=True),
         json.dumps(payload['a_paths'], ensure_ascii=False, sort_keys=True), a_ticket),
    )
    return {'status': 'installed', 'link_id': payload['link_id'], 'a_ticket_id': a_ticket_id}


def deliver_at_booth(db, a_ticket_id, return_id, item_id):
    a_ticket_id = require_text(a_ticket_id, 'invalid_a_ticket_id')
    return_id = require_text(return_id, 'invalid_return_id')
    item_id = require_text(item_id, 'invalid_item_id')
    existing = get_booth_return(db, return_id)
    if existing is not None:
        if (existing['a_ticket_id'], existing['item_id']) != (a_ticket_id, item_id):
            raise Problem(409, 'return_conflict')
        return {'status': 'delivered', 'replayed': True, 'receipt': booth_receipt(existing)}
    ticket = db.execute('SELECT * FROM booth_tickets WHERE a_ticket_id = ?', (a_ticket_id,)).fetchone()
    if ticket is None:
        raise Problem(404, 'unknown_a_ticket')
    ticket = dict(ticket)
    if item_id not in json.loads(ticket['a_choices']):
        raise Problem(409, 'item_not_a_choice')
    if db.execute('SELECT 1 FROM booth_returns WHERE a_ticket_id = ?', (a_ticket_id,)).fetchone():
        raise Problem(409, 'ticket_already_delivered')
    db.execute(
        'INSERT INTO booth_returns(return_id, a_ticket_id, link_id, claim_id, item_id, shift_id, receipt_id) '
        'VALUES (?, ?, ?, ?, ?, ?, ?)',
        (return_id, a_ticket_id, ticket['link_id'], ticket['a_claim_id'], item_id,
         ticket['booth_shift_id'], 'booth-return:' + token_hex(16)),
    )
    return {'status': 'delivered', 'replayed': False, 'receipt': booth_receipt(get_booth_return(db, return_id))}
