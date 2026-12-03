from service_io import Problem

RECEIPT_FIELDS = ('sequence', 'return_id', 'item_id', 'credential', 'claim_id', 'shift_id', 'location')


def make_return_receipt(delivery):
    receipt = {'receipt_id': 'return:' + delivery['return_id']}
    for field in RECEIPT_FIELDS:
        if field in delivery:
            receipt[field] = delivery[field]
    if delivery.get('link_id'):
        receipt['link_id'] = delivery['link_id']
    return receipt


def lookup_return_receipt(db, return_id):
    from returns.ledger import get_delivery
    delivery = get_delivery(db, return_id)
    if delivery is None:
        raise Problem(404, 'unknown_return')
    return {'status': 'delivered', 'receipt': make_return_receipt(delivery)}
