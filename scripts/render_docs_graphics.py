"""Generate dependency-free SVG diagrams used by the project documentation."""
from __future__ import annotations

import argparse
import json
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "docs" / "assets"
DATA = ROOT / "docs" / "data" / "schema-retrieval-sweep.json"

COLORS = {
    "ink": "#172033",
    "muted": "#556176",
    "line": "#A8B3C7",
    "panel": "#FFFFFF",
    "background": "#F5F7FB",
    "blue": "#2563EB",
    "blue_light": "#DBEAFE",
    "violet": "#7C3AED",
    "violet_light": "#EDE9FE",
    "green": "#15803D",
    "green_light": "#DCFCE7",
    "amber": "#B45309",
    "amber_light": "#FEF3C7",
    "red": "#B91C1C",
    "red_light": "#FEE2E2",
}


def header(width: int, height: int, title: str, description: str) -> list[str]:
    return [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-labelledby="title desc">',
        f"<title id=\"title\">{escape(title)}</title>",
        f"<desc id=\"desc\">{escape(description)}</desc>",
        "<defs>",
        '<marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">',
        f'<path d="M 0 0 L 10 5 L 0 10 z" fill="{COLORS["line"]}"/>',
        "</marker>",
        '<filter id="shadow" x="-10%" y="-10%" width="120%" height="130%">',
        '<feDropShadow dx="0" dy="2" stdDeviation="3" flood-color="#172033" flood-opacity="0.12"/>',
        "</filter>",
        "</defs>",
        f'<rect width="{width}" height="{height}" fill="{COLORS["background"]}"/>',
    ]


def rounded_box(x, y, width, height, fill, stroke, radius=14, shadow=True):
    filter_attr = ' filter="url(#shadow)"' if shadow else ""
    return (f'<rect x="{x}" y="{y}" width="{width}" height="{height}" rx="{radius}" '
            f'fill="{fill}" stroke="{stroke}" stroke-width="1.5"{filter_attr}/>')


def text(x, y, value, size=16, color=None, weight=400, anchor="start"):
    return (f'<text x="{x}" y="{y}" text-anchor="{anchor}" '
            f'font-family="Inter, Segoe UI, Arial, sans-serif" font-size="{size}" '
            f'font-weight="{weight}" fill="{color or COLORS["ink"]}">{escape(value)}</text>')


def multiline(x, y, lines, size=14, color=None, weight=400, anchor="start", gap=20):
    output = [
        f'<text x="{x}" y="{y}" text-anchor="{anchor}" '
        f'font-family="Inter, Segoe UI, Arial, sans-serif" font-size="{size}" '
        f'font-weight="{weight}" fill="{color or COLORS["ink"]}">'
    ]
    for index, line in enumerate(lines):
        output.append(f'<tspan x="{x}" dy="{0 if index == 0 else gap}">{escape(line)}</tspan>')
    output.append("</text>")
    return "".join(output)


def arrow(x1, y1, x2, y2, label=None, label_x=None, label_y=None):
    output = [
        f'<path d="M {x1} {y1} L {x2} {y2}" fill="none" stroke="{COLORS["line"]}" '
        'stroke-width="2" marker-end="url(#arrow)"/>'
    ]
    if label:
        output.append(text(label_x or (x1 + x2) / 2, label_y or (y1 + y2) / 2 - 8,
                           label, 12, COLORS["muted"], 600, "middle"))
    return "".join(output)


def render_system_overview() -> str:
    svg = header(
        1280, 720, "Self-correcting text-to-SQL architecture",
        "A question checks an accepted-answer cache before schema selection, a bounded LangGraph agent, read-only SQLite, and an independent evaluator.",
    )
    svg += [
        text(40, 48, "Self-Correcting Text-to-SQL", 28, weight=700),
        text(40, 76, "Runtime workflow and independent evaluation boundary", 15, COLORS["muted"]),
        rounded_box(40, 150, 150, 92, COLORS["panel"], COLORS["blue"]),
        text(115, 183, "Natural-language", 15, weight=700, anchor="middle"),
        text(115, 207, "question", 15, weight=700, anchor="middle"),
        text(115, 227, "CLI or benchmark", 12, COLORS["muted"], anchor="middle"),
        rounded_box(40, 300, 150, 92, COLORS["blue_light"], COLORS["blue"]),
        text(115, 329, "Accepted-answer", 14, weight=700, anchor="middle"),
        text(115, 349, "cache", 14, weight=700, anchor="middle"),
        text(115, 374, "question + DB hash", 11, COLORS["muted"], anchor="middle"),
        rounded_box(245, 118, 220, 158, COLORS["blue_light"], COLORS["blue"]),
        text(355, 151, "Schema selector", 18, weight=700, anchor="middle"),
        multiline(270, 180, ["Full schema", "BM25-style lexical", "Embedding similarity", "FK neighbor/path expansion"], 13, COLORS["ink"], gap=21),
        rounded_box(520, 92, 400, 380, COLORS["panel"], COLORS["violet"]),
        text(720, 126, "LangGraph bounded state machine", 19, weight=700, anchor="middle"),
        rounded_box(560, 158, 132, 62, COLORS["violet_light"], COLORS["violet"], 10, False),
        text(626, 185, "Generate SQL", 14, weight=700, anchor="middle"),
        text(626, 204, "temperature = 0", 11, COLORS["muted"], anchor="middle"),
        rounded_box(748, 158, 132, 62, COLORS["green_light"], COLORS["green"], 10, False),
        text(814, 185, "Execute SQL", 14, weight=700, anchor="middle"),
        text(814, 204, "read-only", 11, COLORS["muted"], anchor="middle"),
        rounded_box(748, 278, 132, 62, COLORS["amber_light"], COLORS["amber"], 10, False),
        text(814, 305, "Self-correct", 14, weight=700, anchor="middle"),
        text(814, 324, "max 2 repairs", 11, COLORS["muted"], anchor="middle"),
        rounded_box(560, 382, 132, 62, COLORS["green_light"], COLORS["green"], 10, False),
        text(626, 409, "Format answer", 14, weight=700, anchor="middle"),
        text(626, 428, "bounded preview", 11, COLORS["muted"], anchor="middle"),
        arrow(115, 242, 115, 300, "lookup", 147, 274),
        '<path d="M 190 340 C 224 340, 218 196, 245 196" fill="none" stroke="#A8B3C7" stroke-width="2" marker-end="url(#arrow)"/>',
        text(216, 274, "miss", 12, COLORS["muted"], 600, "middle"),
        '<path d="M 190 366 C 405 506, 790 505, 980 452" fill="none" stroke="#2563EB" stroke-width="2" stroke-dasharray="7 5" marker-end="url(#arrow)"/>',
        text(395, 483, "accepted hit: no model or embedding call", 12, COLORS["blue"], 600, "middle"),
        arrow(465, 196, 560, 189, "question + DDL", 510, 178),
        arrow(692, 189, 748, 189),
        arrow(814, 220, 814, 278, "SQLite error", 856, 252),
        arrow(748, 309, 692, 309),
        '<path d="M 692 309 C 610 309, 610 250, 626 220" fill="none" stroke="#A8B3C7" stroke-width="2" marker-end="url(#arrow)"/>',
        arrow(748, 205, 692, 382, "rows", 712, 286),
        rounded_box(980, 104, 250, 104, COLORS["violet_light"], COLORS["violet"]),
        text(1105, 139, "Configured model API", 17, weight=700, anchor="middle"),
        multiline(1105, 166, ["SQL generation", "repair and formatting"], 13, COLORS["muted"], anchor="middle", gap=19),
        rounded_box(980, 252, 250, 104, COLORS["green_light"], COLORS["green"]),
        text(1105, 287, "Read-only SQLite", 17, weight=700, anchor="middle"),
        multiline(1105, 314, ["authorizer + deadline", "row and statement limits"], 13, COLORS["muted"], anchor="middle", gap=19),
        arrow(920, 160, 980, 156, "requests", 951, 143),
        arrow(920, 281, 980, 304, "SQL", 950, 274),
        rounded_box(980, 408, 250, 72, COLORS["panel"], COLORS["blue"]),
        text(1105, 438, "Final answer", 17, weight=700, anchor="middle"),
        text(1105, 460, "or explicit failure", 13, COLORS["muted"], anchor="middle"),
        arrow(692, 413, 980, 444),
        rounded_box(245, 548, 220, 106, COLORS["panel"], COLORS["amber"]),
        text(355, 581, "Reference SQL", 17, weight=700, anchor="middle"),
        multiline(355, 606, ["Evaluator only", "never sent to the model"], 13, COLORS["muted"], anchor="middle", gap=19),
        rounded_box(520, 532, 260, 136, COLORS["amber_light"], COLORS["amber"]),
        text(650, 567, "Deterministic evaluator", 17, weight=700, anchor="middle"),
        multiline(650, 596, ["Execute reference SQL", "compare full result values", "preserve duplicates + ordering"], 13, COLORS["ink"], anchor="middle", gap=20),
        rounded_box(840, 548, 220, 106, COLORS["panel"], COLORS["blue"]),
        text(950, 581, "Experiment report", 17, weight=700, anchor="middle"),
        multiline(950, 606, ["accuracy + retries", "tokens + provider health"], 13, COLORS["muted"], anchor="middle", gap=19),
        arrow(465, 601, 520, 601),
        arrow(780, 601, 840, 601),
        '<path d="M 814 472 C 814 505, 760 518, 740 532" fill="none" stroke="#A8B3C7" stroke-width="2" marker-end="url(#arrow)"/>',
        text(40, 698, "Only explicit acceptance populates the cache; benchmarks bypass it.", 13, COLORS["muted"]),
        "</svg>",
    ]
    return "\n".join(svg)


def render_evaluation_layers() -> str:
    svg = header(
        1280, 560, "Evaluation layers",
        "Four complementary layers test deterministic software, schema retrieval, live SQL results, and behavioral responses.",
    )
    svg += [
        text(40, 48, "How the project establishes evidence", 28, weight=700),
        text(40, 76, "Each layer answers a different question; no single percentage proves the whole system.", 15, COLORS["muted"]),
    ]
    cards = [
        (40, COLORS["blue_light"], COLORS["blue"], "1", "Offline software tests",
         ["162 deterministic tests", "routing, safety, scoring", "provider and telemetry contracts"],
         "Does the software behave as specified?"),
        (350, COLORS["violet_light"], COLORS["violet"], "2", "Schema retrieval",
         ["36 reference queries", "gold-table recall", "context size and latency"],
         "Was enough schema supplied?"),
        (660, COLORS["green_light"], COLORS["green"], "3", "Live SQL evaluation",
         ["36 scored prompts", "result equivalence", "retries, tokens, 429s"],
         "Did the generated SQL return the answer?"),
        (970, COLORS["amber_light"], COLORS["amber"], "4", "Behavioral review",
         ["24 diagnostic prompts", "ambiguity and missing data", "read-only boundaries"],
         "Did the response behave appropriately?"),
    ]
    for x, fill, stroke, number, title_value, lines, question in cards:
        svg += [
            rounded_box(x, 120, 270, 340, fill, stroke),
            f'<circle cx="{x + 36}" cy="158" r="20" fill="{stroke}"/>',
            text(x + 36, 164, number, 16, "#FFFFFF", 700, "middle"),
            text(x + 68, 164, title_value, 17, weight=700),
            multiline(x + 24, 215, lines, 14, COLORS["ink"], gap=28),
            f'<line x1="{x + 24}" y1="315" x2="{x + 246}" y2="315" stroke="{stroke}" stroke-opacity="0.35"/>',
            multiline(x + 24, 352, [question], 14, stroke, 700, gap=20),
            multiline(x + 24, 402, ["Does not prove", "the next layer."], 12, COLORS["muted"], gap=18),
        ]
    svg += [
        arrow(310, 290, 340, 290), arrow(620, 290, 650, 290), arrow(930, 290, 960, 290),
        rounded_box(245, 495, 790, 42, COLORS["panel"], COLORS["line"], 10, False),
        text(640, 521, "Claim strength comes from the chain of evidence and its stated limitations.",
             14, COLORS["ink"], 600, "middle"),
        "</svg>",
    ]
    return "\n".join(svg)


def render_retrieval_chart(data: dict) -> str:
    width, height = 1080, 760
    left, right, top, bottom = 110, 1010, 110, 590
    x_min, x_max, y_min, y_max = 40, 102, 80, 102

    def px(value):
        return left + (value - x_min) / (x_max - x_min) * (right - left)

    def py(value):
        return bottom - (value - y_min) / (y_max - y_min) * (bottom - top)

    svg = header(
        width, height, "Schema retrieval trade-off",
        "Complete gold-table recall versus the percentage of Chinook schema characters supplied for lexical and hashing-vector retrieval.",
    )
    svg += [
        text(40, 48, "Schema retrieval trade-off on Chinook", 28, weight=700),
        text(40, 76, "36 scored questions · higher and farther left is better", 15, COLORS["muted"]),
        f'<rect x="{px(40):.1f}" y="{py(102):.1f}" width="{px(75)-px(40):.1f}" '
        f'height="{py(97)-py(102):.1f}" fill="{COLORS["green_light"]}" opacity="0.7"/>',
        text(px(41), py(100.7), "desired region", 12, COLORS["green"], 600),
    ]
    for value in [40, 50, 60, 70, 80, 90, 100]:
        x = px(value)
        svg += [
            f'<line x1="{x:.1f}" y1="{top}" x2="{x:.1f}" y2="{bottom}" stroke="#D7DDE8" stroke-width="1"/>',
            text(x, bottom + 28, f"{value}%", 12, COLORS["muted"], anchor="middle"),
        ]
    for value in [80, 85, 90, 95, 100]:
        y = py(value)
        svg += [
            f'<line x1="{left}" y1="{y:.1f}" x2="{right}" y2="{y:.1f}" stroke="#D7DDE8" stroke-width="1"/>',
            text(left - 15, y + 4, f"{value}%", 12, COLORS["muted"], anchor="end"),
        ]
    svg += [
        f'<line x1="{left}" y1="{bottom}" x2="{right}" y2="{bottom}" stroke="{COLORS["ink"]}" stroke-width="1.5"/>',
        f'<line x1="{left}" y1="{top}" x2="{left}" y2="{bottom}" stroke="{COLORS["ink"]}" stroke-width="1.5"/>',
        text((left + right) / 2, 650, "Schema characters supplied to the model", 14, weight=600, anchor="middle"),
        f'<text x="28" y="{(top + bottom) / 2}" transform="rotate(-90 28 {(top + bottom) / 2})" '
        f'text-anchor="middle" font-family="Inter, Segoe UI, Arial, sans-serif" font-size="14" '
        f'font-weight="600" fill="{COLORS["ink"]}">Cases with complete gold-table recall</text>',
    ]
    series_styles = {
        "lexical": (COLORS["blue"], "Lexical BM25-style"),
        "hashing_vector": (COLORS["violet"], "Hashing-vector baseline"),
    }
    for key, (color, label) in series_styles.items():
        points = data["series"][key]
        coordinates = " ".join(
            f'{px(point["schema_characters_percent"]):.1f},{py(point["complete_recall_percent"]):.1f}'
            for point in points
        )
        svg.append(f'<polyline points="{coordinates}" fill="none" stroke="{color}" stroke-width="3"/>')
        for point in points:
            x = px(point["schema_characters_percent"])
            y = py(point["complete_recall_percent"])
            svg += [
                f'<circle cx="{x:.1f}" cy="{y:.1f}" r="6" fill="{COLORS["panel"]}" stroke="{color}" stroke-width="3"/>',
                text(x, y - 13, f'k={point["top_k"]}', 11, color, 700, "middle"),
            ]
    full = data["series"]["full_schema"][0]
    full_x, full_y = px(full["schema_characters_percent"]), py(full["complete_recall_percent"])
    svg += [
        f'<rect x="{full_x - 7:.1f}" y="{full_y - 7:.1f}" width="14" height="14" fill="{COLORS["green"]}"/>',
        text(full_x - 8, full_y + 28, "full schema", 11, COLORS["green"], 700, "end"),
        f'<line x1="700" y1="40" x2="730" y2="40" stroke="{COLORS["blue"]}" stroke-width="3"/>',
        text(740, 45, series_styles["lexical"][1], 12, COLORS["ink"]),
        f'<line x1="700" y1="68" x2="730" y2="68" stroke="{COLORS["violet"]}" stroke-width="3"/>',
        text(740, 73, series_styles["hashing_vector"][1], 12, COLORS["ink"]),
        rounded_box(570, 684, 430, 48, COLORS["panel"], COLORS["line"], 10, False),
        text(785, 713, "Complete recall required about 90% of this small schema.",
             13, COLORS["ink"], 600, "middle"),
        "</svg>",
    ]
    return "\n".join(svg)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true",
                        help="Fail if generated files differ instead of writing them")
    args = parser.parse_args()
    data = json.loads(DATA.read_text(encoding="utf-8"))
    outputs = {
        ASSETS / "system-overview.svg": render_system_overview(),
        ASSETS / "evaluation-layers.svg": render_evaluation_layers(),
        ASSETS / "schema-retrieval-tradeoff.svg": render_retrieval_chart(data),
    }
    ASSETS.mkdir(parents=True, exist_ok=True)
    changed = []
    for path, content in outputs.items():
        content += "\n"
        if not path.exists() or path.read_text(encoding="utf-8") != content:
            changed.append(path)
            if not args.check:
                path.write_text(content, encoding="utf-8", newline="\n")
    if args.check and changed:
        names = ", ".join(str(path.relative_to(ROOT)) for path in changed)
        raise SystemExit(f"Documentation graphics are stale: {names}")
    action = "Checked" if args.check else "Generated"
    print(f"{action} {len(outputs)} documentation graphics.")


if __name__ == "__main__":
    main()
