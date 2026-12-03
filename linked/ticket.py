"""Opaque, signed booth ticket shared by the desk and the temporary booth.

The desk signs the ticket with the deployment's booth key; the booth verifies
it with the same key before installing it, so a ticket only references a group
the local desk actually issued.
"""
import base64
import json
from hmac import compare_digest
from hmac import new as hmac_new
from hashlib import sha256

DEFAULT_BOOTH_KEY = 'festival-linked-booth-v1'


class InvalidTicket(Exception):
    pass


def _key(value):
    return (value or DEFAULT_BOOTH_KEY).encode('utf-8')


def _encode(payload):
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, allow_nan=False).encode('utf-8')
    return base64.urlsafe_b64encode(raw).decode('ascii').rstrip('=')


def _decode(body):
    padded = body + '=' * (-len(body) % 4)
    return json.loads(base64.urlsafe_b64decode(padded.encode('ascii')).decode('utf-8'))


def sign_ticket(payload, key):
    body = _encode(payload)
    signature = hmac_new(_key(key), body.encode('ascii'), sha256).hexdigest()
    return body + '.' + signature


def verify_ticket(token, key):
    if not isinstance(token, str):
        raise InvalidTicket('ticket is not text')
    body, separator, signature = token.partition('.')
    if not separator or not body:
        raise InvalidTicket('malformed ticket')
    expected = hmac_new(_key(key), body.encode('ascii'), sha256).hexdigest()
    if not compare_digest(signature, expected):
        raise InvalidTicket('bad ticket signature')
    try:
        payload = _decode(body)
    except (ValueError, UnicodeError, TypeError) as error:
        raise InvalidTicket('bad ticket payload') from error
    if not isinstance(payload, dict):
        raise InvalidTicket('bad ticket payload')
    return payload
