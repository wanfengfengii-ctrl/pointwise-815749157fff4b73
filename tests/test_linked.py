"""Full linked-claim flow over real HTTP services."""
from tests.linked_support import LinkedCase


class LinkedOpenTests(LinkedCase):
    def test_named_policy_names_a_distinct_item_per_branch(self):
        answers = {'A': 'Star', 'B': '红绳', 'C': 'M-7'}
        a = {'claim_id': 'a1', 'answers_by_item': {self.star: answers, self.moon: {'A': 'Moon'}}}
        b = {'claim_id': 'b1', 'answers_by_item': {self.star: answers, self.moon: {'A': 'Moon'}}}
        opened = self.open('L1', [self.star, self.moon], a, b)
        self.assertEqual((opened['status'], opened['policy']), ('granted', 'named'))
        self.assertEqual(opened['a_choices'], sorted([self.star, self.moon]))
        self.assertEqual(opened['b_by_a'], {self.star: self.moon, self.moon: self.star})
        self.assertEqual(sorted(opened['b_by_a'].values()), sorted([self.star, self.moon]))
        self.assertNotIn('b_eligible', opened)
        self.assertEqual(self.open('L1', [self.star, self.moon], a, b), opened)
        read = self.f.desk.request('GET', '/linked-claims/L1')
        self.assertEqual({key: read[key] for key in opened}, opened)
        self.assertEqual(read['a_receipt'], None)
        self.assertEqual(read['b_receipt'], None)
        wrong = {'claim_id': 'b1', 'answers_by_item': {self.star: {'A': 'Moon'}}}
        self.assert_problem(409, 'link_conflict', self.open, 'L1', [self.star, self.moon],
                            a, wrong)

    def test_existing_claim_id_and_open_items_are_refused(self):
        answers = {'A': 'Star'}
        self.f.desk.request('POST', '/claims', {
            'claim_id': 'ordinary', 'item_id': self.star, 'answers': answers})
        a = {'claim_id': 'ordinary', 'answers_by_item': {self.star: answers}}
        b = {'claim_id': 'b1', 'answers_by_item': {self.star: answers}}
        self.assert_problem(409, 'claim_conflict', self.open, 'L1', [self.star, self.moon], a, b)
        a2 = {'claim_id': 'a2', 'answers_by_item': {self.star: answers}}
        b2 = {'claim_id': 'b2', 'answers_by_item': {self.star: answers}}
        self.assert_problem(404, 'unknown_booth_shift', self.open, 'L2', [self.star, self.moon], a2, b2, 'missing')
        self.assert_problem(400, 'invalid_item_ids', self.open, 'L3', [self.star], a2, b2)

    def test_b_not_eligible_refuses_the_party(self):
        a = {'claim_id': 'a1', 'answers_by_item': {self.star: {'A': 'Star', 'B': '红绳', 'C': 'M-7'}}}
        b = {'claim_id': 'b1', 'answers_by_item': {self.star: {'A': 'Moon'}}}
        # B is wrong on the only eligible item: no group opens and nobody gets anything.
        self.assert_problem(409, 'item_not_eligible', self.open, 'L1', [self.star, self.moon], a, b)
        self.assert_problem(404, 'unknown_link', self.f.desk.request, 'GET', '/linked-claims/L1')
        self.assertEqual(self.f.desk.request('GET', '/claims/a1'), {'status': 'not_found'})
        self.assertEqual(self.f.desk.request('GET', '/claims/b1'), {'status': 'not_found'})
        # Faulty evidence is still committed unchanged for ordinary use.
        fault = self.f.desk.request('POST', '/claims', {'claim_id': 'bad', 'item_id': self.star,
                                                       'answers': {'A': 'Moon'}})
        self.assertEqual(fault['status'], 'denied')
        good = self.f.desk.request('POST', '/claims', {'claim_id': 'good', 'item_id': self.star,
                                                        'answers': {'A': 'Star', 'B': '红绳', 'C': 'M-7'}})
        self.assertEqual(good['path_id'], 'P-A')

    def test_one_branch_with_no_b_item_refuses_the_whole_group(self):
        third = self.add_item('Leaf')
        a = {'claim_id': 'a1', 'answers_by_item': {
            self.star: {'A': 'Star', 'B': '红绳', 'C': 'M-7'}, self.moon: {'A': 'Moon'},
            third: {'A': 'Leaf'}}}
        # B only qualifies on X, so the X branch would leave B nothing.
        b = {'claim_id': 'b1', 'answers_by_item': {self.star: {'A': 'Star'}}}
        self.assert_problem(409, 'linked_claim_infeasible', self.open, 'L1',
                            [self.star, self.moon, third], a, b)
        self.assert_problem(404, 'unknown_link', self.f.desk.request, 'GET', '/linked-claims/L1')
        self.assertEqual(self.f.desk.request('GET', '/shifts/front')['deliveries'], [])
