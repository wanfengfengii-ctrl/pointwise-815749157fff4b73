"""Opening a linked claim.

Private evidence is evaluated per item with the ordinary claim rules: NFC /
strip / casefold / NFC comparison, the item's fixed path order and the desk's
current shown / pending observations.  The first fully matched, definitely
undisclosed path is adopted for each item.  Items with a pending-only match
have no qualification.

A must end up with at least one eligible item.  For every item A could really
pick, B must be able to receive a distinct eligible item.  Under the published
``named`` policy a distinct B item is named per A choice; under ``at_pickup``
B keeps a list of eligible items deliverable on each branch.
"""
import json
from secrets import token_hex

from claims.attempts import get_attempt
from intake.catalog import get_public_item
from intake.custody import get_custody_location
from linked.model import ADVERTISED_POLICY, delivered_item_ids, eligible_path, get_linked, item_in_open_link
from linked.ticket import sign_ticket
from returns.ledger import get_shift
from service_io import Problem, require_object, require_text


def _item_set(item_ids):
    if not isinstance(item_ids, list) or not 2 <= len(item_ids) <= 3:
        raise Problem(400, 'invalid_item_ids')
    for item_id in item_ids:
        require_text(item_id, 'invalid_item_id')
    if len(set(item_ids)) != len(item_ids):
        raise Problem(400, 'duplicate_item_ids')
    return sorted(item_ids)


def _party(body, field, item_ids):
    part = require_object(body.get(field), 'invalid_party')
    claim_id = require_text(part.get('claim_id'), 'invalid_claim_id')
    answers = require_object(part.get('answers_by_item'), 'invalid_answers_by_item')
    for item_id, value in answers.items():
        if item_id not in item_ids:
            raise Problem(400, 'invalid_answers_by_item')
        require_object(value, 'invalid_answers')
    return claim_id, answers


def _dump(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def feasible(a_choices, b_choices):
    """Every item A may deliver leaves B some eligible item other than it."""
    return all(any(candidate != item_id for candidate in b_choices) for item_id in a_choices)


def named_mapping(a_choices, b_choices):
    """Per-branch named B item; prefer an injective assignment when possible.

    Branches are mutually exclusive, so a named item may repeat across branches
    as long as it is never the very item A delivered on that branch.  When a
    distinct-per-branch assignment exists it is used, because the guarantee
    reads most naturally that way.
    """
    injective = _injective(sorted(a_choices), b_choices)
    if injective is not None:
        return injective
    mapping = {}
    for item_id in sorted(a_choices):
        options = [candidate for candidate in b_choices if candidate != item_id]
        if not options:
            return None
        mapping[item_id] = options[0]
    return mapping


def _injective(order, b_choices):
    """A perfect matching of A's choice set onto B's items, or None."""
    if len(b_choices) < len(order):
        return None
    options = {item_id: [candidate for candidate in b_choices if candidate != item_id]
               for item_id in order}
    return _match({item_id: options[item_id] for item_id in order})


def _match(options, used=None):
    """Kuhn's augmenting-path matching over small item sets."""
    used = set() if used is None else used
    assignment = {}

    def augment(item_id, seen):
        for candidate in options[item_id]:
            if candidate in seen:
                continue
            seen.add(candidate)
            if candidate not in assignment or augment(assignment[candidate], seen):
                assignment[candidate] = item_id
                return True
        return False

    for item_id in options:
        if not augment(item_id, set()):
            return None
    return {item: candidate for candidate, item in assignment.items()}


def _claim_elsewhere(db, claim_id, a_claim_id, b_claim_id):
    """A and B ids must be fresh: no existing claim or link already uses them."""
    if get_attempt(db, claim_id) is not None:
        return True
    if db.execute('SELECT 1 FROM linked_claims WHERE a_claim_id = ? OR b_claim_id = ?',
                  (claim_id, claim_id)).fetchone():
        return True
    return False


def open_link(db, link_id, item_ids, booth_shift_id, a, b, booth_key):
    link_id = require_text(link_id, 'invalid_link_id')
    item_ids = _item_set(item_ids)
    booth_shift_id = require_text(booth_shift_id, 'invalid_booth_shift_id')
    existing = get_linked(db, link_id)
    if existing is not None:
        return _replay(db, existing, item_ids, booth_shift_id, a, b, booth_key)
    if get_shift(db, booth_shift_id) is None:
        raise Problem(404, 'unknown_booth_shift')
    a_claim_id, a_answers = _party({'a': a}, 'a', item_ids)
    b_claim_id, b_answers = _party({'b': b}, 'b', item_ids)
    if a_claim_id == b_claim_id:
        raise Problem(409, 'claim_conflict')
    for claim_id in (a_claim_id, b_claim_id):
        if _claim_elsewhere(db, claim_id, a_claim_id, b_claim_id):
            raise Problem(409, 'claim_conflict')
    for item_id in item_ids:
        if get_public_item(db, item_id) is None or get_custody_location(db, item_id) is None:
            raise Problem(404, 'unknown_item')
        if item_in_open_link(db, item_id):
            raise Problem(409, 'item_in_open_link')
    delivered = delivered_item_ids(db)
    if any(item_id in delivered for item_id in item_ids):
        raise Problem(409, 'item_already_delivered')

    a_paths, b_paths = {}, {}
    for item_id in item_ids:
        path = eligible_path(db, item_id, a_answers.get(item_id, {}))
        if path is not None:
            a_paths[item_id] = path
        path = eligible_path(db, item_id, b_answers.get(item_id, {}))
        if path is not None:
            b_paths[item_id] = path
    if not a_paths or not b_paths:
        raise Problem(409, 'item_not_eligible')
    if not feasible(a_paths, b_paths):
        raise Problem(409, 'linked_claim_infeasible')

    policy = ADVERTISED_POLICY
    a_choices = sorted(a_paths)
    if policy == 'named':
        b_by_a = named_mapping(a_choices, sorted(b_paths))
        b_eligible = sorted(set(b_by_a.values()))
    else:
        b_by_a = {}
        b_eligible = sorted(b_paths)

    a_ticket_id = 'T-' + token_hex(16)
    b_credential = 'B-' + token_hex(16)
    ticket = sign_ticket({
        'link_id': link_id, 'a_ticket_id': a_ticket_id, 'a_claim_id': a_claim_id,
        'booth_shift_id': booth_shift_id, 'a_choices': a_choices, 'a_paths': a_paths,
    }, booth_key)
    db.execute(
        'INSERT INTO linked_claims(link_id, booth_shift_id, item_ids, policy, a_claim_id, '
        'b_claim_id, a_answers, b_answers, a_ticket_id, a_ticket, b_credential, a_choices, '
        'a_paths, b_paths, b_by_a, b_eligible) '
        'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
        (link_id, booth_shift_id, _dump(item_ids), policy, a_claim_id, b_claim_id,
         _dump({item: dict(a_answers.get(item, {})) for item in item_ids}),
         _dump({item: dict(b_answers.get(item, {})) for item in item_ids}),
         a_ticket_id, ticket, b_credential, _dump(a_choices), _dump(a_paths),
         _dump(b_paths), _dump(b_by_a), _dump(b_eligible)),
    )
    for item_id in item_ids:
        db.execute('INSERT INTO linked_members(link_id, item_id, a_path, b_path) VALUES (?, ?, ?, ?)',
                   (link_id, item_id, a_paths.get(item_id), b_paths.get(item_id)))
    db.execute('INSERT INTO linked_credentials(token, link_id, role) VALUES (?, ?, ?)',
               (b_credential, link_id, 'b'))
    return _granted(get_linked(db, link_id))


def _replay(db, link, item_ids, booth_shift_id, a, b, booth_key):
    a_claim_id, a_answers = _party({'a': a}, 'a', item_ids)
    b_claim_id, b_answers = _party({'b': b}, 'b', item_ids)
    if (link['item_ids'] != _dump(item_ids) or link['booth_shift_id'] != booth_shift_id
            or link['a_claim_id'] != a_claim_id or link['b_claim_id'] != b_claim_id
            or link['a_answers'] != _dump({item: dict(a_answers.get(item, {})) for item in item_ids})
            or link['b_answers'] != _dump({item: dict(b_answers.get(item, {})) for item in item_ids})):
        raise Problem(409, 'link_conflict')
    return _granted(link)


def _granted(link):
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
    }
    if link['policy'] == 'named':
        body['b_by_a'] = json.loads(link['b_by_a'])
    else:
        body['b_eligible'] = json.loads(link['b_eligible'])
    return body
