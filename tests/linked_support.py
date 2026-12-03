"""A temporary booth that can be stopped and restarted across tests."""
from contextlib import ExitStack

from booth.http import serve_booth
from board.screen_http import serve_screen
from claims.desk_http import serve_desk
from linked.ticket import DEFAULT_BOOTH_KEY
from seed import install_samples
from service_io import JsonClient, LinkUnavailable, running
from secrets import token_hex

from returns.ledger import get_shift


class RoutingTransport:
    """The desk's two upstream links, with the booth made stop-able."""

    def __init__(self, screen):
        self.screen = screen
        self.booth = None

    def request(self, method, path, body=None):
        if path.startswith('/booth-returns/'):
            if self.booth is None:
                raise LinkUnavailable('booth is stopped')
            return self.booth.request(method, path, body)
        return self.screen.request(method, path, body)

    def request_raw(self, method, path, body=None):
        if path.startswith('/booth-returns/'):
            if self.booth is None:
                raise LinkUnavailable('booth is stopped')
            return self.booth.request_raw(method, path, body)
        return self.screen.request_raw(method, path, body)


class LinkedCase(__import__('unittest').TestCase):
    def setUp(self):
        import unittest
        from pathlib import Path
        import tempfile
        directory = self.enterContext(tempfile.TemporaryDirectory(prefix='festival-linked-test-'))
        self.root = Path(directory)
        self.f = Festival(self.root)
        self.addCleanup(self.f.close)
        self.star = self.f.refs['items']['star']
        self.moon = self.f.refs['items']['moon']
        self.third = None

    def assert_problem(self, status, code, call, *args):
        from service_io import Problem
        with self.assertRaises(Problem) as captured:
            call(*args)
        self.assertEqual((captured.exception.status, captured.exception.code), (status, code))

    def open(self, link_id, items, a, b, shift='front'):
        return self.f.desk.request('POST', '/linked-claims', {
            'link_id': link_id, 'item_ids': items, 'booth_shift_id': shift, 'a': a, 'b': b})

    def install(self, ticket):
        return self.f.booth.request('POST', '/booth-tickets', {'a_ticket': ticket})

    def booth_return(self, ticket_id, return_id, item_id):
        return self.f.booth.request('POST', '/booth-returns', {
            'a_ticket_id': ticket_id, 'return_id': return_id, 'item_id': item_id})

    def confirm(self, link_id, return_id):
        return self.f.desk.request('POST', f'/linked-claims/{link_id}/confirm',
                                   {'return_id': return_id})

    def redeem(self, return_id, item_id, credential, shift='front'):
        return self.f.desk.request('POST', '/returns', {
            'return_id': return_id, 'item_id': item_id, 'credential': credential,
            'shift_id': shift})

    def add_item(self, text):
        item = self.f.desk.request('POST', '/items', {
            'description': '蓝色帆布袋', 'location': '东台 E-3', 'features': {'A': text}})['item_id']
        self.f.desk.request('POST', '/paths', {'item_id': item, 'paths': [
            {'path_id': 'P-' + text, 'members': [{'item_id': item, 'feature_id': 'A'}]}]})
        return item

    def add_third(self):
        self.third = self.add_item('Leaf')
        return self.third


class Festival:
    def __init__(self, directory):
        self.directory = directory
        self.key = token_hex(24)
        self.booth_key = DEFAULT_BOOTH_KEY
        self.refs = install_samples(directory)
        self.stack = ExitStack()
        self.booth_stack = None
        self.booth = None
        screen_port = self.stack.enter_context(
            running(serve_screen(self.directory / 'screen.sqlite3', self.key)))
        self.screen = JsonClient(screen_port, self.key)
        self.transport = RoutingTransport(self.screen)
        desk_port = self.stack.enter_context(
            running(serve_desk(self.directory / 'desk.sqlite3', self.transport)))
        self.desk = JsonClient(desk_port)
        self.start_booth()

    def start_booth(self):
        booth = serve_booth(self.directory / 'booth.sqlite3', self.booth_key)
        self.booth_stack = ExitStack()
        port = self.booth_stack.enter_context(running(booth))
        self.booth = JsonClient(port)
        self.transport.booth = self.booth

    def stop_booth(self):
        self.transport.booth = None
        self.booth = None
        if self.booth_stack is not None:
            self.booth_stack.close()
            self.booth_stack = None

    def close(self):
        self.stop_booth()
        self.stack.close()

    def reopen(self):
        self.close()
        self.stack = ExitStack()
        screen_port = self.stack.enter_context(
            running(serve_screen(self.directory / 'screen.sqlite3', self.key)))
        self.screen = JsonClient(screen_port, self.key)
        self.transport = RoutingTransport(self.screen)
        desk_port = self.stack.enter_context(
            running(serve_desk(self.directory / 'desk.sqlite3', self.transport)))
        self.desk = JsonClient(desk_port)
        self.start_booth()
