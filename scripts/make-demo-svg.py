#!/usr/bin/env python3
"""Turns the output of scripts/e2e-test.sh into an animated terminal SVG for the README.

    ./scripts/e2e-test.sh | tee e2e.log
    python3 scripts/make-demo-svg.py e2e.log docs/images/e2e-demo.svg

Only PASS/FAIL lines, section headers and the summary are kept. The SVG needs no
JavaScript (CSS animation only), so GitHub renders it inline.
"""

import html
import re
import sys

ANSI = re.compile(r"\x1b\[[0-9;]*m")
LINE_H = 19
VISIBLE = 22
WIDTH = 860
STEP = 0.28  # seconds between lines
HOLD = 6.0  # seconds the final screen stays before the loop restarts


def load(path):
    lines = [("cmd", "$ ./scripts/e2e-test.sh")]
    with open(path, encoding="utf-8", errors="replace") as f:
        for raw in f:
            text = ANSI.sub("", raw.rstrip("\n")).rstrip()
            if not text.strip() or "WARNING" in text:
                continue
            if text.strip().startswith(("PASS ", "FAIL ")):
                kind = "pass" if text.strip().startswith("PASS") else "fail"
                lines.append((kind, text.strip()[5:]))
            elif re.match(r"^\d+ passed, \d+ failed$", text.strip()):
                lines.append(("blank", ""))
                lines.append(("sum", text.strip()))
            elif not text.startswith(" "):
                lines.append(("blank", ""))
                lines.append(("head", text.strip()))
    return lines


def render(lines):
    n = len(lines)
    total = n * STEP + HOLD
    body_h = VISIBLE * LINE_H + 16
    height = body_h + 36
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{height}" viewBox="0 0 {WIDTH} {height}" '
        'role="img" aria-label="Terminal recording of the end-to-end test">',
        "<style>",
        "text{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,'Liberation Mono',monospace;font-size:13.5px;"
        "white-space:pre}",
        ".cmd{fill:#e6edf3}.head{fill:#e6edf3;font-weight:bold}.ok{fill:#3fb950;font-weight:bold}"
        ".no{fill:#f85149;font-weight:bold}.t{fill:#c9d1d9}.sum{fill:#3fb950;font-weight:bold}",
        ".l{opacity:0}",
    ]
    # line i becomes visible at i*STEP and stays until the loop ends
    for i in range(n):
        start = i * STEP / total * 100
        out.append(f"@keyframes s{i}{{0%,{start:.3f}%{{opacity:0}}{start + 0.01:.3f}%,100%{{opacity:1}}}}")
        out.append(f".l{i}{{animation:s{i} {total:.2f}s linear infinite}}")
    # scroll the content up once the window is full
    frames = ["0%{transform:translateY(0)}"]
    for i in range(VISIBLE, n):
        p = i * STEP / total * 100
        y_before = -(i - VISIBLE) * LINE_H
        frames.append(f"{p:.3f}%{{transform:translateY({y_before}px)}}")
        frames.append(f"{p + 0.01:.3f}%{{transform:translateY({y_before - LINE_H}px)}}")
    frames.append(f"100%{{transform:translateY({-max(0, n - VISIBLE) * LINE_H}px)}}")
    out.append("@keyframes scroll{" + "".join(frames) + "}")
    out.append(f".scroll{{animation:scroll {total:.2f}s linear infinite}}")
    out.append("</style>")
    out.append(f'<rect width="{WIDTH}" height="{height}" rx="8" fill="#0d1117"/>')
    out.append(f'<rect width="{WIDTH}" height="28" rx="8" fill="#161b22"/>')
    out.append(f'<rect y="20" width="{WIDTH}" height="8" fill="#161b22"/>')
    for x, c in ((18, "#ff5f56"), (38, "#ffbd2e"), (58, "#27c93f")):
        out.append(f'<circle cx="{x}" cy="14" r="6" fill="{c}"/>')
    out.append(f'<text x="{WIDTH // 2}" y="18" text-anchor="middle" fill="#8b949e" style="font-size:12px">'
               "jml-lab: end-to-end test</text>")
    out.append(f'<clipPath id="win"><rect x="0" y="34" width="{WIDTH}" height="{body_h}"/></clipPath>')
    out.append('<g clip-path="url(#win)"><g class="scroll">')
    for i, (kind, text) in enumerate(lines):
        y = 34 + 16 + i * LINE_H
        t = html.escape(text)
        if kind == "pass":
            inner = f'<tspan class="ok">  PASS</tspan><tspan class="t"> {t}</tspan>'
        elif kind == "fail":
            inner = f'<tspan class="no">  FAIL</tspan><tspan class="t"> {t}</tspan>'
        else:
            inner = f'<tspan class="{ {"cmd": "cmd", "head": "head", "sum": "sum"}.get(kind, "t") }">{t}</tspan>'
        out.append(f'<text class="l l{i}" x="16" y="{y}">{inner}</text>')
    out.append("</g></g></svg>")
    return "\n".join(out) + "\n"


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    svg = render(load(sys.argv[1]))
    with open(sys.argv[2], "w", encoding="utf-8", newline="\n") as f:
        f.write(svg)
    print(f"wrote {sys.argv[2]}")


if __name__ == "__main__":
    main()
