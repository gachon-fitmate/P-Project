"""Print hanger events received by the laptop on the local network."""

import argparse
from http.server import BaseHTTPRequestHandler, HTTPServer
import json


class Receiver(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path != "/events/hanger":
            self.send_error(404)
            return
        try:
            length = int(self.headers["Content-Length"])
            if not 0 < length <= 4096:
                raise ValueError("invalid length")
            event = json.loads(self.rfile.read(length))
            if not isinstance(event, dict) or set(event) != {"slot_id", "sequence", "state"}:
                raise ValueError("invalid event")
            if (type(event["slot_id"]) is not int or not 1 <= event["slot_id"] <= 8
                    or type(event["sequence"]) is not int or event["sequence"] < 1
                    or event["state"] not in ("empty_hanger", "with_clothes", "unknown")):
                raise ValueError("invalid fields")
        except (TypeError, ValueError):
            self.send_error(400, "Invalid hanger event")
            return
        print(json.dumps(event), flush=True)
        self.send_response(204)
        self.end_headers()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8766)
    args = parser.parse_args()
    try:
        with HTTPServer((args.host, args.port), Receiver) as server:
            print(f"Listening on {args.host}:{args.port}/events/hanger", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    except OSError as exc:
        parser.exit(1, f"오류: {exc}\n")


if __name__ == "__main__":
    main()
