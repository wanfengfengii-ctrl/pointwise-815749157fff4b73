import argparse
import json
from contextlib import contextmanager
from http.client import HTTPConnection
from pathlib import Path
from secrets import token_hex
from tempfile import TemporaryDirectory

from board.screen_http import serve_screen
from claims.desk_http import serve_desk
from seed import install_samples
from service_io import JsonClient, json_bytes, running


def exchange(port, method, path, body=None, *, headers=None, discard=False):
    client = HTTPConnection("127.0.0.1", port, timeout=3)
    fields = {"Content-Type": "application/json", **(headers or {})}
    try:
        client.request(method, path, None if body is None else json_bytes(body), fields)
        with client.getresponse() as response:
            if discard:
                return None
            return response.status, json.load(response)
    finally:
        client.close()


def post(port, path, body):
    status, result = exchange(port, "POST", path, body)
    if status != 200:
        raise AssertionError((path, status, result))
    return result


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
def sample_service(directory, port=0):
    refs = install_samples(directory)
    key = token_hex(24)
    with running(serve_screen(directory / "screen.sqlite3", key)) as screen_port:
        with serve_desk(directory / "desk.sqlite3", JsonClient(screen_port, key), port) as server:
            yield server, refs


def check_v1():
    with TemporaryDirectory(prefix="festival-linked-") as folder:
        with sample_service(Path(folder)) as (server, refs), running(server) as port:
            ids, answers = example(port, refs)
            item = ids["X"]
            grants = [post(port, "/claims", {"claim_id": identifier, "item_id": item,
                                            "answers": answers[item]})
                      for identifier in ("baseline-first", "baseline-second")]
            assert all(grant["status"] == "granted" and grant["path_id"] == "P-A" for grant in grants)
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
            assert status == 200 and report["deliveries"] == [{"claim": grants[0], "receipt": replay["receipt"]}]
            assert {row["item_id"] for row in report["still_held"]} == {ids["Y"], ids["Z"]}
    print(json.dumps({"case": "v1_same_item_two_claims", "claim_paths": ["P-A", "P-A"],
                      "first_return_replayed": True, "second_return_status": 409,
                      "shift_return_count": len(report["deliveries"])}, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description="Festival sample and HTTP verification fixture")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve")
    serve.add_argument("--host", required=True, choices=["127.0.0.1"])
    serve.add_argument("--port", required=True, type=int)
    serve.add_argument("--data-dir", type=Path, default=Path("work-data"))
    commands.add_parser("check-v1")
    options = parser.parse_args()
    if options.command == "check-v1":
        check_v1()
    else:
        with sample_service(options.data_dir, options.port) as (server, _):
            server.serve_forever()


if __name__ == "__main__":
    main()
