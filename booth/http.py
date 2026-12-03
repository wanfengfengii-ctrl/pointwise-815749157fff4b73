"""Serve the field booth over HTTP."""
import argparse
import os

from booth.store import deliver_at_booth, get_booth_return, initialize_booth, install_ticket, booth_receipt
from linked.ticket import DEFAULT_BOOTH_KEY
from service_io import JsonHandler, Problem, connection, listen, transaction


def make_booth_handler(database, key):
    class BoothHandler(JsonHandler):
        def route(self, method, parts, body):
            with connection(database) as db:
                if method == 'GET' and len(parts) == 2 and parts[0] == 'booth-returns':
                    with transaction(db):
                        row = get_booth_return(db, parts[1])
                        if row is None:
                            raise Problem(404, 'unknown_return')
                        return {'status': 'delivered', 'receipt': booth_receipt(row)}
                with transaction(db, write=True):
                    if method == 'POST' and parts == ['booth-tickets']:
                        return install_ticket(db, body.get('a_ticket'), key)
                    if method == 'POST' and parts == ['booth-returns']:
                        return deliver_at_booth(db, body.get('a_ticket_id'), body.get('return_id'),
                                                body.get('item_id'))
                raise Problem(404, 'unknown_route')

    return BoothHandler


def serve_booth(database, key, port=0):
    initialize_booth(database)
    return listen(make_booth_handler(database, key), port)


def main():
    parser = argparse.ArgumentParser(description='Serve the festival link booth')
    parser.add_argument('--db', required=True)
    parser.add_argument('--port', type=int, default=8767)
    args = parser.parse_args()
    key = os.environ.get('FESTIVAL_BOOTH_KEY') or DEFAULT_BOOTH_KEY
    with serve_booth(args.db, key, args.port) as server:
        server.serve_forever()


if __name__ == '__main__':
    main()
