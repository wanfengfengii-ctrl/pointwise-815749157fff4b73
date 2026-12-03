"""Linked handover flow: booth install, A delivery, confirm, B collection."""
import unittest

from tests.linked_support import LinkedCase


FULL = {'A': 'Star', 'B': '红绳', 'C': 'M-7'}


class LinkedFlowTests(LinkedCase):
    def two_item_link(self, link_id='L1'):
        a = {'claim_id': 'a-' + link_id,
             'answers_by_item': {self.star: FULL, self.moon: {'A': 'Moon'}}}
        b = {'claim_id': 'b-' + link_id,
             'answers_by_item': {self.star: FULL, self.moon: {'A': 'Moon'}}}
        return self.open(link_id, [self.star, self.moon], a, b)

    def test_booth_install_return_and_single_first_delivery(self):
        opened = self.two_item_link()
        installed = self.install(opened['a_ticket'])
        self.assertEqual(installed, {'status': 'installed', 'link_id': 'L1',
                                     'a_ticket_id': opened['a_ticket_id']})
        self.assertEqual(self.install(opened['a_ticket']), installed)
        delivered = self.booth_return(opened['a_ticket_id'], 'a-ret', self.star)
        self.assertEqual((delivered['status'], delivered['replayed']), ('delivered', False))
        receipt = delivered['receipt']
        self.assertEqual(receipt['link_id'], 'L1')
        self.assertEqual(receipt['claim_id'], 'a-L1')
        self.assertEqual(receipt['item_id'], self.star)
        replay = self.booth_return(opened['a_ticket_id'], 'a-ret', self.star)
        self.assertTrue(replay['replayed'])
        self.assertEqual(replay['receipt'], receipt)
        self.assert_problem(409, 'ticket_already_delivered', self.booth_return,
                            opened['a_ticket_id'], 'a-ret-2', self.moon)
        self.assertEqual(self.f.booth.request('GET', '/booth-returns/a-ret'),
                         {'status': 'delivered', 'receipt': receipt})

    def test_booth_rejects_a_forged_or_unknown_ticket(self):
        self.assert_problem(404, 'unknown_a_ticket', self.install, 'forged.ticket')
        self.assert_problem(404, 'unknown_a_ticket', self.booth_return, 'T-absent', 'r1', self.star)
        self.assert_problem(404, 'unknown_return', self.f.booth.request, 'GET', '/booth-returns/none')

    def test_booth_refuses_an_item_outside_a_choices(self):
        opened = self.two_item_link()
        self.install(opened['a_ticket'])
        self.assert_problem(409, 'item_not_a_choice', self.booth_return,
                            opened['a_ticket_id'], 'a-bad', 'I-foreign')

    def test_confirm_is_pending_while_booth_absent_then_replays(self):
        opened = self.two_item_link()
        self.install(opened['a_ticket'])
        delivered = self.booth_return(opened['a_ticket_id'], 'a-ret', self.star)
        self.f.stop_booth()
        self.assertEqual(self.confirm('L1', 'a-ret'), {'status': 'pending'})
        self.assertEqual(self.f.desk.request('GET', '/linked-claims/L1')['a_receipt'], None)
        self.f.start_booth()
        confirmed = self.confirm('L1', 'a-ret')
        self.assertEqual(confirmed['status'], 'confirmed')
        self.assertEqual(confirmed['receipt'], delivered['receipt'])
        self.assertEqual(self.confirm('L1', 'a-ret'), confirmed)
        self.assert_problem(409, 'return_mismatch', self.confirm, 'L1', 'other-ret')

    def test_confirm_rejects_a_receipt_from_another_group(self):
        opened = self.two_item_link('L1')
        first, second = self.add_item('Pine'), self.add_item('Cedar')
        a = {'claim_id': 'a-L2', 'answers_by_item': {first: {'A': 'Pine'}}}
        b = {'claim_id': 'b-L2', 'answers_by_item': {second: {'A': 'Cedar'}}}
        opened2 = self.open('L2', [first, second], a, b)
        self.install(opened2['a_ticket'])
        self.booth_return(opened2['a_ticket_id'], 'b-ret', first)
        self.install(opened['a_ticket'])
        self.booth_return(opened['a_ticket_id'], 'a-ret', self.star)
        # b-ret belongs to L2; it cannot confirm L1.
        self.assert_problem(409, 'return_mismatch', self.confirm, 'L1', 'b-ret')
        self.assertEqual(self.confirm('L1', 'a-ret')['status'], 'confirmed')
        self.assert_problem(409, 'return_mismatch', self.confirm, 'L2', 'a-ret')

    def test_a_confirmed_but_missing_receipt_stays_pending(self):
        opened = self.two_item_link()
        self.install(opened['a_ticket'])
        self.booth_return(opened['a_ticket_id'], 'a-ret', self.star)
        self.f.stop_booth()
        self.assertEqual(self.confirm('L1', 'a-ret'), {'status': 'pending'})
        # The desk never took anything on faith; once the booth is back the real receipt confirms.
        self.f.start_booth()
        self.assertEqual(self.confirm('L1', 'a-ret')['status'], 'confirmed')
