import argparse
import json
import threading
from contextlib import ExitStack, contextmanager
from http.client import HTTPConnection
from pathlib import Path
from secrets import token_hex
from tempfile import TemporaryDirectory

from board.screen_http import serve_screen
from booth.http import serve_booth
from claims.desk_http import serve_desk
from linked.ticket import DEFAULT_BOOTH_KEY
from linked.transport import LinkedTransport
from seed import install_samples
from service_io import JsonClient, json_bytes, running


def exchange(port, method, path, body=None, *, discard=False):
    client = HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        client.request(method, path, None if body is None else json_bytes(body),
                       {"Content-Type": "application/json"})
        with client.getresponse() as response:
            if discard:
                return None
            return response.status, json.load(response)
    finally:
        client.close()


def request(port, method, path, body=None):
    status, result = exchange(port, method, path, body)
    if status != 200:
        raise AssertionError((method, path, status, result))
    return result


def post(port, path, body):
    return request(port, "POST", path, body)


def example(port, refs):
    third = post(port, "/items", {
        "description": "蓝色帆布袋", "location": "东台 E-3", "features": {"A": "Leaf"},
    })["item_id"]
    post(port, "/paths", {"item_id": third, "paths": [{
        "path_id": "P-L", "members": [{"item_id": third, "feature_id": "A"}],
    }]})
    ids = {"X": refs["items"]["star"], "Y": refs["items"]["moon"], "Z": third}
    answers = {ids["X"]: {"A": "Star", "B": "红绳", "C": "M-7"},
               ids["Y"]: {"A": "Moon"}, ids["Z"]: {"A": "Leaf"}}
    return ids, answers


@contextmanager
def sample_service(directory, port=0, booth_port=0, with_booth=True):
    """Start the screen, the temp booth, and the desk on their own databases."""
    refs = install_samples(directory)
    key = token_hex(24)
    with ExitStack() as stack:
        screen_port = stack.enter_context(running(serve_screen(directory / "screen.sqlite3", key)))
        screen = JsonClient(screen_port, key)
        booth = None
        if with_booth:
            booth = JsonClient(stack.enter_context(
                running(serve_booth(directory / "booth.sqlite3", DEFAULT_BOOTH_KEY, booth_port))))
        transport = LinkedTransport(screen, booth) if booth is not None else screen
        desk = stack.enter_context(serve_desk(directory / "desk.sqlite3", transport, port))
        yield desk, refs, booth, screen


def check_v1():
    with TemporaryDirectory(prefix="festival-linked-") as folder:
        with sample_service(Path(folder), with_booth=False) as (server, refs, _, _):
            with running(server) as port:
                ids, answers = example(port, refs)
                item = ids["X"]
                grants = [post(port, "/claims", {"claim_id": identifier, "item_id": item,
                                                "answers": answers[item]})
                          for identifier in ("baseline-first", "baseline-second")]
                assert all(grant["status"] == "granted" and grant["path_id"] == "P-A"
                           for grant in grants)
                first = {"return_id": "baseline-return", "item_id": item,
                         "credential": grants[0]["credential"], "shift_id": "front"}
                exchange(port, "POST", "/returns", first, discard=True)
                replay = post(port, "/returns", first)
                assert replay["replayed"] is True and replay["receipt"]["item_id"] == item
                status, error = exchange(port, "POST", "/returns", {
                    **first, "return_id": "baseline-later", "credential": grants[1]["credential"],
                })
                assert (status, error["error"]) == (409, "item_already_delivered")
                status, report = exchange(port, "GET", "/shifts/front")
                assert status == 200
                assert report["deliveries"] == [{"claim": grants[0], "receipt": replay["receipt"]}]
                assert {row["item_id"] for row in report["still_held"]} == {ids["Y"], ids["Z"]}
            print(json.dumps({"case": "v1_same_item_two_claims", "claim_paths": ["P-A", "P-A"],
                              "first_return_replayed": True, "second_return_status": 409,
                              "shift_return_count": len(report["deliveries"])},
                             ensure_ascii=False))


def check_linked():
    """Named policy: A takes X, B waits, confirm, B takes Y; ordinary X is refused."""
    with TemporaryDirectory(prefix="festival-linked-") as folder:
        root = Path(folder)
        with sample_service(root) as (server, refs, booth, _):
            booth_port = booth.origin.rsplit(":", 1)[1]
            with running(server) as port:
                ids, answers = example(port, refs)
                opened = post(port, "/linked-claims", {
                    "link_id": "check-link", "item_ids": [ids["X"], ids["Y"]],
                    "booth_shift_id": "front",
                    "a": {"claim_id": "check-a",
                          "answers_by_item": {item: answers[item] for item in (ids["X"], ids["Y"])}},
                    "b": {"claim_id": "check-b",
                          "answers_by_item": {item: answers[item] for item in (ids["X"], ids["Y"])}},
                })
                assert opened["status"] == "granted" and opened["policy"] == "named"
                assert opened["b_by_a"] == {ids["X"]: ids["Y"], ids["Y"]: ids["X"]}
                installed = post(int(booth_port), "/booth-tickets", {"a_ticket": opened["a_ticket"]})
                assert installed["status"] == "installed"
                delivered = post(int(booth_port), "/booth-returns", {
                    "a_ticket_id": opened["a_ticket_id"], "return_id": "check-a-return",
                    "item_id": ids["X"]})
                assert delivered["replayed"] is False
                replay = post(int(booth_port), "/booth-returns", {
                    "a_ticket_id": opened["a_ticket_id"], "return_id": "check-a-return",
                    "item_id": ids["X"]})
                assert replay["replayed"] is True and replay["receipt"] == delivered["receipt"]
                old = post(port, "/claims", {"claim_id": "check-old", "item_id": ids["X"],
                                            "answers": answers[ids["X"]]})
                status, pending_b = exchange(port, "POST", "/returns", {
                    "return_id": "early-b", "item_id": ids["Y"],
                    "credential": opened["b_credential"], "shift_id": "next"})
                assert status == 202 and pending_b == {"status": "pending"}
                confirmed = post(port, "/linked-claims/check-link/confirm",
                                 {"return_id": "check-a-return"})
                assert confirmed["status"] == "confirmed"
                assert confirmed["receipt"] == delivered["receipt"]
                status, error = exchange(port, "POST", "/returns", {
                    "return_id": "old-before", "item_id": ids["X"],
                    "credential": old["credential"], "shift_id": "front"})
                assert (status, error["error"]) == (409, "item_reserved_by_link")
                b = post(port, "/returns", {"return_id": "check-b-return", "item_id": ids["Y"],
                                            "credential": opened["b_credential"], "shift_id": "next"})
                assert b["status"] == "delivered" and b["replayed"] is False
                front = request(port, "GET", "/shifts/front")
                nxt = request(port, "GET", "/shifts/next")
                assert [(row["role"], row["claim"]["item_id"]) for row in front["deliveries"]] == [
                    ("a", ids["X"])]
                assert [(row["role"], row["claim"]["item_id"]) for row in nxt["deliveries"]] == [
                    ("b", ids["Y"])]
    print(json.dumps({"case": "linked_open_confirm_collect", "policy": opened["policy"],
                      "a_item": ids["X"], "b_item": ids["Y"],
                      "b_before_confirm": "pending", "ordinary_x_after_confirm": 409},
                     ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description="Festival sample and HTTP verification fixture")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve")
    serve.add_argument("--host", required=True, choices=["127.0.0.1"])
    serve.add_argument("--port", required=True, type=int)
    serve.add_argument("--booth-port", type=int, default=0)
    serve.add_argument("--data-dir", type=Path, default=Path("work-data"))
    booth = commands.add_parser("serve-booth")
    booth.add_argument("--db", required=True, type=Path)
    booth.add_argument("--port", required=True, type=int)
    commands.add_parser("check-v1")
    commands.add_parser("check-linked")
    options = parser.parse_args()
    if options.command == "check-v1":
        check_v1()
    elif options.command == "check-linked":
        check_linked()
    elif options.command == "serve-booth":
        server = serve_booth(options.db, DEFAULT_BOOTH_KEY, options.port)
        with running(server) as port:
            print(json.dumps({"booth_port": port}), flush=True)
            threading.Event().wait()
    else:
        with sample_service(options.data_dir, options.port, options.booth_port) as (server, _, _, _):
            server.serve_forever()


if __name__ == "__main__":
    main()
