"""Writes the values of design/tokens.json into the page styles and the apps.

uv run python design/export.py          write
uv run python design/export.py --check  only say whether something is out of date
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
NOTE = "Made from design/tokens.json by design/export.py. Do not edit."


def words(name: str) -> str:
    return "".join(part.capitalize() for part in name.split("-"))


def styles(tokens: dict[str, Any], now: str) -> str:
    """Only the color values inside the two :root blocks change; the rest of the file is written by hand."""
    blocks = iter(["light", "dark"])

    def fill(block: re.Match[str]) -> str:
        shade = next(blocks)
        text = block[0]
        for name, color in tokens["colors"].items():
            text = re.sub(rf"--{name}: #[0-9a-f]{{6}};", f"--{name}: {color[shade]};", text)
        return text

    text = re.sub(r":root \{.*?\}", fill, now, count=2, flags=re.S)
    return re.sub(r"--radius: \d+px", f"--radius: {tokens['radius']['card']}px", text)


def kotlin(tokens: dict[str, Any]) -> str:
    out = [f"// {NOTE}", "package com.mehzsolution.businessconnector.ui.theme", ""]
    out += ["import androidx.compose.ui.graphics.Color", "import androidx.compose.ui.unit.dp", ""]
    for shade in ("light", "dark"):
        out.append(f"internal object {shade.capitalize()}Tokens {{")
        for name, color in tokens["colors"].items():
            value = words(name)[0].lower() + words(name)[1:]
            out.append(f"    val {value} = Color(0xFF{color[shade][1:].upper()})")
        out += ["}", ""]
    out.append("internal object Space {")
    out += [f"    val {name} = {size}.dp" for name, size in tokens["space"].items()]
    out += [f"    val {name}Radius = {size}.dp" for name, size in tokens["radius"].items()]
    out += [f"    val target = {tokens['target']['android']}.dp", "}", ""]
    return "\n".join(out)


def swift(tokens: dict[str, Any]) -> str:
    out = [f"// {NOTE}", "", "import SwiftUI", "import UIKit", ""]
    out += ["/// Each color changes by itself between light and dark.", "enum Tint {"]
    for name, color in tokens["colors"].items():
        value = words(name)[0].lower() + words(name)[1:]
        out.append(
            f"    static let {value} = color(0x{color['light'][1:].upper()}, 0x{color['dark'][1:].upper()})"
        )
    out += [
        "",
        "    private static func color(_ light: UInt32, _ dark: UInt32) -> Color {",
        "        Color(uiColor: UIColor { about in",
        "            let value = about.userInterfaceStyle == .dark ? dark : light",
        "            func part(_ shift: UInt32) -> CGFloat { CGFloat(value >> shift & 0xFF) / 255 }",
        "            return UIColor(red: part(16), green: part(8), blue: part(0), alpha: 1)",
        "        })",
        "    }",
        "}",
        "",
        "enum Space {",
    ]
    out += [f"    static let {name}: CGFloat = {size}" for name, size in tokens["space"].items()]
    out += [f"    static let {name}Radius: CGFloat = {size}" for name, size in tokens["radius"].items()]
    out += [f"    static let target: CGFloat = {tokens['target']['ios']}", "}", ""]
    return "\n".join(out)


def launch(tokens: dict[str, Any]) -> str:
    """The launch screen of the iPhone app can only take its color from a file of Xcode."""

    def shade(name: str) -> dict[str, Any]:
        value = tokens["colors"]["mast"][name][1:].upper()
        parts = {part: f"0x{value[at : at + 2]}" for part, at in (("red", 0), ("green", 2), ("blue", 4))}
        return {
            "color": {"color-space": "srgb", "components": {"alpha": "1.000", **parts}},
            "idiom": "universal",
        }

    dark = {"appearances": [{"appearance": "luminosity", "value": "dark"}], **shade("dark")}
    colors = {"colors": [shade("light"), dark], "info": {"author": "xcode", "version": 1}}
    return json.dumps(colors, indent=2) + "\n"


def xaml(tokens: dict[str, Any]) -> str:
    out = [f"<!-- {NOTE} -->", "<ResourceDictionary"]
    out.append('    xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"')
    out.append('    xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml">')
    out.append("    <ResourceDictionary.ThemeDictionaries>")
    for shade in ("light", "dark"):
        key = "Light" if shade == "light" else "Default"
        out.append(f'        <ResourceDictionary x:Key="{key}">')
        for name, color in tokens["colors"].items():
            value = color[shade].upper()
            out.append(f'            <SolidColorBrush x:Key="Bc{words(name)}Brush" Color="{value}" />')
        out.append('            <SolidColorBrush x:Key="BcEdgeBrush" Color="Transparent" />')
        out.append("        </ResourceDictionary>")
    # In a contrast theme the person's own colors win.
    system = {
        "paper": "Window",
        "card": "Window",
        "brand": "Highlight",
        "brand-dark": "Highlight",
        "on-brand": "HighlightText",
        "bench": "Window",
        "mast": "Window",
        "mast-light": "Window",
        "signal": "Highlight",
        "signal-dark": "Highlight",
        "on-signal": "HighlightText",
    } | {name: "Window" for name in tokens["colors"] if name.endswith("-soft") and name != "on-mast-soft"}
    out.append('        <ResourceDictionary x:Key="HighContrast">')
    for name in tokens["colors"]:
        color = f"{{ThemeResource SystemColor{system.get(name, 'WindowText')}Color}}"
        out.append(f'            <SolidColorBrush x:Key="Bc{words(name)}Brush" Color="{color}" />')
    # There all grounds are the same, so cards need an edge.
    edge = "{ThemeResource SystemColorWindowTextColor}"
    out.append(f'            <SolidColorBrush x:Key="BcEdgeBrush" Color="{edge}" />')
    out += ["        </ResourceDictionary>", "    </ResourceDictionary.ThemeDictionaries>"]
    for name, size in tokens["space"].items():
        out.append(f'    <x:Double x:Key="BcSpace{words(name)}">{size}</x:Double>')
    for name, size in tokens["radius"].items():
        out.append(f'    <CornerRadius x:Key="BcRadius{words(name)}">{size}</CornerRadius>')
    return "\n".join([*out, "</ResourceDictionary>", ""])


def main() -> int:
    tokens = json.loads((ROOT / "design" / "tokens.json").read_text(encoding="utf-8"))
    css = ROOT / "connector" / "static" / "app.css"
    theme = "java/com/mehzsolution/businessconnector/ui/theme/Tokens.kt"
    wanted = {
        css: styles(tokens, css.read_text(encoding="utf-8")),
        ROOT / "android" / "app" / "src" / "main" / theme: kotlin(tokens),
        ROOT / "windows" / "BusinessConnector.App" / "Themes" / "Tokens.xaml": xaml(tokens),
        ROOT / "ios" / "App" / "Tokens.swift": swift(tokens),
        ROOT / "ios" / "App" / "Assets.xcassets" / "LaunchGround.colorset" / "Contents.json": launch(tokens),
    }
    old = [path for path, text in wanted.items() if not path.exists() or path.read_text(encoding="utf-8") != text]
    if "--check" in sys.argv:
        for path in old:
            print("out of date:", path.relative_to(ROOT).as_posix())
        return 1 if old else 0
    for path in old:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(wanted[path], encoding="utf-8", newline="\n")
        print("wrote", path.relative_to(ROOT).as_posix())
    return 0


if __name__ == "__main__":
    sys.exit(main())
