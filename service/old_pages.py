"""python -m service.old_pages <port>: the Streamlit pages that have not been rebuilt, for the desktop window."""
import sys
from pathlib import Path

from service.watch import end_with_parent

if __name__ == "__main__":
    end_with_parent()
    from streamlit.web import cli
    sys.argv = ["streamlit", "run", str(Path(__file__).resolve().parent.parent / "app.py"), "--server.port", sys.argv[1], "--server.address", "127.0.0.1",
                "--server.headless", "true", "--server.fileWatcherType", "none", "--browser.gatherUsageStats", "false", "--client.toolbarMode", "viewer"]
    sys.exit(cli.main())
