"""Open the window: `python -m ep133_mcp.app`."""

from pathlib import Path

import mido
import webview

from ..env import load_env
from .api import Api


def main() -> None:
    # macOS sends plug and unplug news to the thread that first asks about MIDI. Page calls run on
    # threads that end at once, so without this the window never sees a change.
    mido.get_input_names()
    load_env()          # the Freesound key
    api = Api()
    window = webview.create_window("EP-133", str(Path(__file__).with_name("index.html")), js_api=api,
                                   width=1440, height=900, min_size=(1100, 700), background_color="#1E222A")
    # Closing or quitting halfway through could leave the EP-133 not answering, or a project half written.
    window.events.closing += lambda: not api._working.locked()
    webview.start()


if __name__ == "__main__":
    main()
