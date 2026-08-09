import argparse
import select
import socket
import socketserver
from typing import ClassVar


class FixedTargetHandler(socketserver.BaseRequestHandler):
    target_host: ClassVar[str]
    target_port: ClassVar[int]
    idle_timeout_seconds: ClassVar[int] = 60

    def handle(self) -> None:
        upstream = socket.create_connection(
            (self.target_host, self.target_port),
            timeout=20,
        )
        try:
            sockets = [self.request, upstream]
            for current in sockets:
                current.setblocking(False)
            idle_rounds = 0
            while idle_rounds < 2:
                readable, _, _ = select.select(
                    sockets,
                    [],
                    [],
                    self.idle_timeout_seconds,
                )
                if not readable:
                    idle_rounds += 1
                    continue
                idle_rounds = 0
                for current in readable:
                    payload = current.recv(65536)
                    if not payload:
                        return
                    target = upstream if current is self.request else self.request
                    target.sendall(payload)
        finally:
            upstream.close()


class LocalOnlyForwarder(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Loopback-only fixed target TCP forwarder"
    )
    parser.add_argument("--listen-port", type=int, required=True)
    parser.add_argument("--target-host", required=True)
    parser.add_argument("--target-port", type=int, required=True)
    args = parser.parse_args()
    if not 1024 <= args.listen_port <= 65535:
        raise ValueError("listen port must be between 1024 and 65535")
    if args.target_host != "api.tushare.pro" or args.target_port != 80:
        raise ValueError("this forwarder is restricted to api.tushare.pro:80")
    FixedTargetHandler.target_host = args.target_host
    FixedTargetHandler.target_port = args.target_port
    with LocalOnlyForwarder(
        ("127.0.0.1", args.listen_port),
        FixedTargetHandler,
    ) as server:
        server.serve_forever(poll_interval=0.5)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
