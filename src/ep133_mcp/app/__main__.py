"""Open the window: `python -m ep133_mcp.app`."""

from pathlib import Path

import webview

from .api import Api


def main() -> None:
    webview.create_window("EP-133", str(Path(__file__).with_name("index.html")), js_api=Api(),
                          width=1440, height=900, min_size=(960, 600), background_color="#1E222A")
    webview.start()


if __name__ == "__main__":
    main()
