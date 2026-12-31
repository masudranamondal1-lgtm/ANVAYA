"""A program started by the window ends with it: the window holds our standard input open while it lives."""
import os
import sys
import threading


def end_with_parent(on_end=None) -> None:
    def wait():
        try:
            while sys.stdin.buffer.read(1024):
                pass
        except (OSError, ValueError, AttributeError):
            pass
        try:
            if on_end:
                on_end()
        finally:
            os._exit(0)
    threading.Thread(target=wait, daemon=True).start()
