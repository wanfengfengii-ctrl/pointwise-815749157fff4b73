"""B's collection and ordinary-delivery protection around an open group."""
import unittest

from tests.linked_support import LinkedCase


FULL = {'A': 'Star', 'B': '红绳', 'C': 'M-7'}


class NamedCollectionTests(LinkedCase):
    def setUp(self):
        super().setUp()
        self.pine = self.add_item('Pine')
        self.cedar = self.add_item('Cedar')
        # A and B each qualify on all three; a 3-cycle keeps every branch named.
        a = {'claim_id': 'a1', 'answers_by_item': {
            self.star: FULL, self.moon: {'A': 'Moon'}, self.pine: {'A': 'Pine'}}}
        b = {'claim_id': 'b1', 'answers_by_item': {
            self.star: FULL, self.moon: {'A': 'Moon'}, self.pine: {'A': 'Pine'}}}
        self.opened = self.open('L1', [self.star, self.moon, self.pine], a, b)
        self.assertEqual(self.opened['status'], 'granted')
        self.assertEqual(set(self.opened['b_by_a']), {self.star, self.moon, self.pine})
        self.assertEqual(set(self.opened['b_by_a'].values()), {self.star, self.moon, self.pine})
        for branch, promised in self.opened['b_by_a'].items():
            self.assertNotEqual(branch, promised)

    def deliver_a(self, item_id, return_id='a-ret'):
        self.install(self.opened['a_ticket'])
        self.booth_return(self.opened['a_ticket_id'], return_id, item_id)
        return self.confirm('L1', return_id)

    def promised(self, branch):
        return self.opened['b_by_a'][branch]

    def test_b_waits_until_confirm_then_collects_the_named_item(self):
        self.install(self.opened['a_ticket'])
        self.booth_return(self.opened['a_ticket_id'], 'a-ret', self.star)
        self.assertEqual(self.redeem('b-ret', self.moon, self.opened['b_credential']),
                         {'status': 'pending'})
        self.confirm('L1', 'a-ret')
        target = self.promised(self.star)
        collected = self.redeem('b-ret', target, self.opened['b_credential'])
        self.assertEqual((collected['status'], collected['replayed']), ('delivered', False))
        self.assertEqual(collected['receipt']['item_id'], target)
        self.assertEqual(collected['receipt']['link_id'], 'L1')
        replay = self.redeem('b-ret', target, self.opened['b_credential'])
        self.assertTrue(replay['replayed'])
        self.assertEqual(replay['receipt'], collected['receipt'])
        self.assert_problem(409, 'return_conflict', self.redeem, 'b-ret-2', target,
                            self.opened['b_credential'])

    def test_b_cannot_take_another_branch_item(self):
        self.deliver_a(self.star)
        wrong = next(item for item in (self.star, self.moon, self.pine)
                     if item != self.star and item != self.promised(self.star))
        self.assert_problem(409, 'not_promised_item', self.redeem, 'b-ret', wrong,
                            self.opened['b_credential'])
        self.assertEqual(self.redeem('b-ok', self.promised(self.star),
                                     self.opened['b_credential'])['status'], 'delivered')

    def test_ordinary_return_cannot_break_a_live_promise(self):
        star_claim = self.f.desk.request('POST', '/claims', {
            'claim_id': 'old-star', 'item_id': self.star, 'answers': FULL})
        moon_claim = self.f.desk.request('POST', '/claims', {
            'claim_id': 'old-moon', 'item_id': self.moon, 'answers': {'A': 'Moon'}})
        pine_claim = self.f.desk.request('POST', '/claims', {
            'claim_id': 'old-pine', 'item_id': self.pine, 'answers': {'A': 'Pine'}})
        # Before confirmation none of A's choices is excluded.
        for return_id, item, credential in (
                ('r-star', self.star, star_claim['credential']),
                ('r-moon', self.moon, moon_claim['credential']),
                ('r-pine', self.pine, pine_claim['credential'])):
            self.assert_problem(409, 'item_reserved_by_link', self.redeem, return_id, item,
                                credential)
        self.deliver_a(self.star)
        # After confirmation only the promised branch item is protected.
        target = self.promised(self.star)
        credentials = {self.star: star_claim['credential'], self.moon: moon_claim['credential'],
                       self.pine: pine_claim['credential']}
        self.assert_problem(409, 'item_reserved_by_link', self.redeem, 'r-target', target,
                            credentials[target])
        other = next(item for item in (self.moon, self.pine) if item != target)
        self.assertEqual(self.redeem('r-other', other, credentials[other])['status'], 'delivered')

    def promised_credential(self, target, star_claim, moon_claim, pine_claim):
        return {self.star: star_claim['credential'], self.moon: moon_claim['credential'],
                self.pine: pine_claim['credential']}[target]

    def test_shift_report_counts_a_and_b_once_in_branch_shifts(self):
        self.deliver_a(self.star)
        target = self.promised(self.star)
        self.redeem('b-ret', target, self.opened['b_credential'], 'next')
        front = self.f.desk.request('GET', '/shifts/front')
        nxt = self.f.desk.request('GET', '/shifts/next')
        self.assertEqual(len(front['deliveries']), 1)
        self.assertEqual(len(nxt['deliveries']), 1)
        a_entry, b_entry = front['deliveries'][0], nxt['deliveries'][0]
        self.assertEqual((a_entry['link_id'], a_entry['role'], a_entry['claim']['claim_id'],
                          a_entry['claim']['item_id'], a_entry['claim']['path_id']),
                         ('L1', 'a', 'a1', self.star, 'P-A'))
        self.assertEqual((b_entry['link_id'], b_entry['role'], b_entry['claim']['claim_id'],
                          b_entry['claim']['item_id']), ('L1', 'b', 'b1', target))
        self.assertEqual(a_entry['receipt']['item_id'], self.star)
        self.assertEqual(b_entry['receipt']['item_id'], target)
        self.assertEqual({row['item_id'] for row in front['still_held']},
                         {self.moon, self.pine, self.cedar} - {self.star, target})

    def test_switch_branch_switches_the_named_item(self):
        self.deliver_a(self.moon, 'a-ret-moon')
        first = self.promised(self.moon)
        self.assertEqual(self.redeem('b-ret', first, self.opened['b_credential'])['status'],
                         'delivered')
        wrong = next(item for item in (self.star, self.pine) if item != first)
        # B has already collected; another request from the same group is a conflict.
        self.assert_problem(409, 'return_conflict', self.redeem, 'b-wrong', wrong,
                            self.opened['b_credential'])
        # The same b credential may only ever yield the one collection it already made.
        self.assert_problem(409, 'return_conflict', self.redeem, 'a-ret-moon-2',
                            self.moon, self.opened['b_credential'])

    def test_read_is_stable_and_replays_survive_reopen(self):
        self.deliver_a(self.star)
        target = self.promised(self.star)
        self.redeem('b-ret', target, self.opened['b_credential'], 'next')
        before = self.f.desk.request('GET', '/linked-claims/L1')
        self.f.reopen()
        self.assertEqual(self.f.desk.request('GET', '/linked-claims/L1'), before)
        replay = self.redeem('b-ret', target, self.opened['b_credential'], 'next')
        self.assertTrue(replay['replayed'])
        self.assertEqual(self.confirm('L1', 'a-ret')['status'], 'confirmed')
        self.assertEqual(self.f.booth.request('GET', '/booth-returns/a-ret')['status'], 'delivered')
