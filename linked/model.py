"""Shared projection, eligibility and protection helpers for linked claims."""
import json

from board.dispatch import read_display_observations
from intake.features import list_item_features
from rules.eligibility import classify_paths
from rules.match import matching_paths
from rules.paths import list_item_paths

POLICIES = ('named', 'at_pickup')
ADVERTISED_POLICY = 'named'


def get_linked(db, link_id):
    row = db.execute('SELECT * FROM linked_claims WHERE link_id = ?', (link_id,)).fetchone()
    return dict(row) if row else None


def item_in_open_link(db, item_id):
    row = db.execute(
        'SELECT linked_claims.complete FROM linked_members '
        'JOIN linked_claims USING (link_id) WHERE linked_members.item_id = ?', (item_id,),
    ).fetchone()
    return row is not None and not row['complete']


def link_for_b_credential(db, token):
    row = db.execute(
        "SELECT link_id FROM linked_credentials WHERE token = ? AND role = 'b'", (token,),
    ).fetchone()
    return get_linked(db, row['link_id']) if row else None


def eligible_path(db, item_id, answers):
    """First fully matched, definitely undisclosed path, or None."""
    paths = list_item_paths(db, item_id)
    if not paths:
        return None
    shown, pending = read_display_observations(db, item_id)
    matched = matching_paths(paths, list_item_features(db, item_id), answers)
    state, path_id = classify_paths(matched, shown, pending)
    return path_id if state == 'granted' else None


def is_delivered(db, item_id):
    """An item is physically gone once the desk records it or A's handover is confirmed."""
    if db.execute('SELECT 1 FROM deliveries WHERE item_id = ?', (item_id,)).fetchone() is not None:
        return True
    return db.execute(
        'SELECT 1 FROM linked_claims WHERE a_confirmed = 1 AND a_item_id = ?', (item_id,),
    ).fetchone() is not None


def delivered_item_ids(db):
    gone = {row['item_id'] for row in db.execute('SELECT item_id FROM deliveries')}
    gone |= {row['a_item_id'] for row in db.execute(
        'SELECT a_item_id FROM linked_claims WHERE a_confirmed = 1')}
    return gone


def _b_scope(link):
    if link['policy'] == 'named':
        return sorted(json.loads(link['b_by_a']).values())
    return json.loads(link['b_eligible'])


def ordinary_delivery_conflict(db, item_id):
    """True when an ordinary first delivery of ``item_id`` breaks a live promise."""
    for row in db.execute('SELECT * FROM linked_claims WHERE complete = 0'):
        link = dict(row)
        if not link['a_confirmed']:
            choices = set(json.loads(link['a_choices']))
            if item_id in choices and not is_delivered(db, item_id):
                return True
            if link['policy'] == 'named':
                if item_id in set(json.loads(link['b_by_a']).values()):
                    return True
            else:
                eligible = json.loads(link['b_eligible'])
                for branch in choices:
                    others = [candidate for candidate in eligible
                              if candidate != branch and candidate != item_id]
                    if not others:
                        return True
        else:
            if item_id == link['a_item_id']:
                return True
            if link['b_return_id'] is None:
                if link['policy'] == 'named':
                    if item_id == json.loads(link['b_by_a']).get(link['a_item_id']):
                        return True
                else:
                    eligible = json.loads(link['b_eligible'])
                    others = [candidate for candidate in eligible
                              if candidate != link['a_item_id'] and candidate != item_id]
                    if not others:
                        return True
    return False



def link_status(db, link):
    body = {
        'status': 'granted',
        'link_id': link['link_id'],
        'policy': link['policy'],
        'a_claim_id': link['a_claim_id'],
        'b_claim_id': link['b_claim_id'],
        'a_ticket_id': link['a_ticket_id'],
        'a_ticket': link['a_ticket'],
        'a_choices': json.loads(link['a_choices']),
        'b_credential': link['b_credential'],
        'a_receipt': json.loads(link['a_receipt']) if link['a_receipt'] else None,
        'b_receipt': json.loads(link['b_receipt']) if link['b_receipt'] else None,
    }
    if link['policy'] == 'named':
        body['b_by_a'] = json.loads(link['b_by_a'])
    else:
        body['b_eligible'] = json.loads(link['b_eligible'])
    if link['a_confirmed']:
        body['a_item_id'] = link['a_item_id']
    if link['b_return_id'] is not None:
        body['b_item_id'] = link['b_item_id']
    return body


def b_promise(link, a_item_id):
    if link['policy'] == 'named':
        return json.loads(link['b_by_a']).get(a_item_id)
    return None


def b_acceptable(link, a_item_id, item_id):
    """Whether B may deliver ``item_id`` after A delivered ``a_item_id``."""
    if item_id == a_item_id:
        return False
    if link['policy'] == 'named':
        return item_id == b_promise(link, a_item_id)
    return item_id in json.loads(link['b_eligible'])
