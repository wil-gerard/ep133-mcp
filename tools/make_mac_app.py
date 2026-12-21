"""Put EP-133.app in ~/Applications: an icon that opens the window from this checkout.

    uv run --extra app python tools/make_mac_app.py

The app only points here, so it always runs the current code, and moving this folder or
its .venv breaks it until this is run again.
"""

import plistlib
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

from AppKit import NSBitmapImageRep, NSCompositingOperationCopy, NSGraphicsContext, NSImage, NSPNGFileType
from Foundation import NSMakeRect, NSZeroRect

ROOT = Path(__file__).resolve().parents[1]
APP = Path.home() / "Applications/EP-133.app"


def png(svg: NSImage, size: int) -> bytes:
    rep = NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
        None, size, size, 8, 4, True, False, "NSCalibratedRGBColorSpace", 0, 0)
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.setCurrentContext_(NSGraphicsContext.graphicsContextWithBitmapImageRep_(rep))
    svg.drawInRect_fromRect_operation_fraction_(
        NSMakeRect(0, 0, size, size), NSZeroRect, NSCompositingOperationCopy, 1.0)
    NSGraphicsContext.restoreGraphicsState()
    return bytes(rep.representationUsingType_properties_(NSPNGFileType, {}))


def write_icon(target: Path) -> None:
    svg = NSImage.alloc().initWithContentsOfFile_(str(ROOT / "src/ep133_mcp/app/icon.svg"))
    with tempfile.TemporaryDirectory(suffix=".iconset") as folder:
        for size in (16, 32, 128, 256, 512):
            (Path(folder) / f"icon_{size}x{size}.png").write_bytes(png(svg, size))
            (Path(folder) / f"icon_{size}x{size}@2x.png").write_bytes(png(svg, size * 2))
        subprocess.run(["iconutil", "-c", "icns", folder, "-o", str(target)], check=True)


def main() -> None:
    contents = APP / "Contents"
    (contents / "MacOS").mkdir(parents=True, exist_ok=True)
    (contents / "Resources").mkdir(exist_ok=True)
    (contents / "Info.plist").write_bytes(plistlib.dumps({
        "CFBundleName": "EP-133",
        "CFBundleIdentifier": "local.ep133.app",
        "CFBundleExecutable": "EP-133",
        "CFBundleIconFile": "EP-133",
        "CFBundlePackageType": "APPL",
        "NSHighResolutionCapable": True,
    }))
    write_icon(contents / "Resources/EP-133.icns")
    launcher = contents / "MacOS/EP-133"
    launcher.write_text(f"#!/bin/sh\nexec {shlex.quote(sys.executable)} -m ep133_mcp.app\n")
    launcher.chmod(0o755)
    print(f"Made {APP}")


if __name__ == "__main__":
    main()
