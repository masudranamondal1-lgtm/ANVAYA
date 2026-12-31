"""python -m service [--data FOLDER] [--with-parent]

Starts the service and prints one line, `ANVAYA_READY <address>`, that opens the interface. With --with-parent it
stops when the program that started it does.
"""
import argparse
import os
import sys
from pathlib import Path


def main() -> int:
    a = argparse.ArgumentParser()
    a.add_argument("--data")
    a.add_argument("--with-parent", action="store_true")
    a.add_argument("--port", type=int)
    args = a.parse_args()
    if args.data:
        Path(args.data).mkdir(parents=True, exist_ok=True)
        os.environ["ANVAYA_HOME"] = str(Path(args.data).resolve())
    import uvicorn
    from database import db
    from service import server
    from service.ports import free_port
    from service.watch import end_with_parent
    server.set_up_log()
    try:
        db.init_db()
    except Exception as exc:
        server.log.exception("the database could not be opened")
        print(f"ANVAYA_FAILED The database could not be opened: {exc}", flush=True)
        return 1
    if args.with_parent:
        end_with_parent(server.old_pages.stop)
    port = args.port or free_port()
    app, key = server.create(port)

    class Server(uvicorn.Server):
        async def startup(self, sockets=None):
            await super().startup(sockets)
            if self.started:
                print(f"ANVAYA_READY http://127.0.0.1:{port}/?key={key}", flush=True)
    try:
        Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", access_log=False)).run()
    finally:
        server.old_pages.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
