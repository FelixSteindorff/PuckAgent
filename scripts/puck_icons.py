#!/usr/bin/env python3
"""Draw Puck's icon for the iPhone, web, relay and desktop apps from one shape.

    uv run --no-project --with cairosvg --with pillow python scripts/puck_icons.py

Run it after merging nanoMuse, then `npm run build` in web/. The drawings in assets/brand/puck/
and the Android resources (android/src/android/app/src/main/res) come from the design package
and are not touched: after a merge, keep our side of ic_launcher*, ic_stat_nanomuse and
ic_launcher_*colors. The colours are described in docs/brand.md.
"""

from __future__ import annotations

import io
import json
from pathlib import Path

import cairosvg
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
IOS = ROOT / "android" / "src" / "ios"
LETTER = (
    "M26 78 L26 39 C26 27 34 21 45 21 L54 21 C68 21 76 29 76 41 C76 53 67 61 54 61 L38 61 L38 78 "
    "C38 81.31 35.31 84 32 84 C28.69 84 26 81.31 26 78 Z M38 39 L38 49 L54 49 C60.2 49 64 46.3 64 41 "
    "C64 36 60.2 33 54 33 L45 33 C40.5 33 38 35 38 39 Z"
)
DOT = "M83 11 C87.42 11 91 14.58 91 19 C91 23.42 87.42 27 83 27 C78.58 27 75 23.42 75 19 C75 14.58 78.58 11 83 11 Z"
NIGHT, NIGHT_DARK, LAVENDER, AMBER = "#12182C", "#090E1B", "#F1EDFF", "#FFC277"
INK, RUST = "#272052", "#9C4B13"  # the mark on a light page
HEAD = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'


def mark(letter: str = LAVENDER, dot: str = AMBER) -> str:
    return f'<path d="{LETTER}" fill="{letter}"/><path d="{DOT}" fill="{dot}"/>'


def tile(
    background: str = NIGHT, *, rounded: bool = True, letter: str = LAVENDER, dot: str = AMBER
) -> str:
    """The app icon. Rounded, it has a hairline edge so that it keeps its shape on a dark page."""
    edge = 'x=".3" y=".3" width="99.4" height="99.4" rx="27" stroke="#3B4468" stroke-width=".6"'
    box = edge if rounded else 'width="100" height="100"'
    return f'{HEAD}<rect {box} fill="{background}"/><g transform="translate(5 5) scale(.89)">{mark(letter, dot)}</g></svg>\n'


def picture(svg: str, size: int, *, solid: bool = False) -> Image.Image:
    image = Image.open(
        io.BytesIO(cairosvg.svg2png(svg.encode(), output_width=size, output_height=size))
    )
    return image.convert("RGB" if solid else "RGBA")


def save(path: str, image: Image.Image) -> None:
    (ROOT / path).parent.mkdir(parents=True, exist_ok=True)
    image.save(ROOT / path, optimize=True)
    print(" ", path)


def main() -> None:
    bare = f"{HEAD}{mark(INK, RUST)}</svg>\n"
    for path in ("web/public", "cloud/nanomuse_cloud/console"):
        (ROOT / path / "icon.svg").write_text(tile(), "utf-8")
        (ROOT / path / "mark.svg").write_text(bare, "utf-8")
    for size in (192, 512):
        save(f"web/public/icon-{size}.png", picture(tile(), size))
    save("docs/app-icon.png", picture(tile(), 512))
    save("harness/desktop/resources/logo.png", picture(tile(), 256))
    save("harness/desktop/resources/app-icon.png", picture(tile(), 1024))
    for size in (16, 24, 32, 48, 64, 128, 256, 512):
        save(f"harness/desktop/resources/icons/{size}x{size}.png", picture(tile(), size))
    picture(tile(), 1024).save(ROOT / "harness/desktop/mac/computer-use/AppIcon.icns")

    # iPhone: the system rounds the tile. The two alternates are icon sets of the catalogue, so
    # Xcode makes every size Apple asks for; the pictures beside them are the chooser's previews.
    light = tile(LAVENDER, rounded=False, letter=INK, dot=RUST)
    for name, svg in (("AppIcon-Light", light), ("AppIcon-Dark", tile(NIGHT_DARK, rounded=False))):
        folder = f"android/src/ios/Assets.xcassets/{name}.appiconset"
        save(f"{folder}/{name}.png", picture(svg, 1024, solid=True))
        image = {
            "filename": f"{name}.png",
            "idiom": "universal",
            "platform": "ios",
            "size": "1024x1024",
        }
        contents = {"images": [image], "info": {"author": "xcode", "version": 1}}
        (ROOT / folder / "Contents.json").write_text(json.dumps(contents, indent=2) + "\n", "utf-8")
        save(f"android/src/ios/Resources/AlternateIcons/{name}.png", picture(svg, 256, solid=True))
    save(
        "android/src/ios/Resources/AlternateIcons/AppIcon-Puck.png",
        picture(tile(rounded=False), 256, solid=True),
    )

    launch = IOS / "NanoMuse/NanoMuseLaunch.xcassets/NanoMuseLaunchMark.imageset"
    images: list[dict[str, object]] = []
    for look, colours in (("", (INK, RUST)), ("-dark", (LAVENDER, AMBER))):
        for scale in (2, 3):
            name = f"mark{look}@{scale}x.png"
            save(
                str((launch / name).relative_to(ROOT)),
                picture(f"{HEAD}{mark(*colours)}</svg>", 120 * scale),
            )
            entry: dict[str, object] = {
                "filename": name,
                "idiom": "universal",
                "scale": f"{scale}x",
            }
            if look:
                entry["appearances"] = [{"appearance": "luminosity", "value": "dark"}]
            images.append(entry)
    contents = {"images": images, "info": {"author": "xcode", "version": 1}}
    (launch / "Contents.json").write_text(json.dumps(contents, indent=2) + "\n", "utf-8")


if __name__ == "__main__":
    main()
