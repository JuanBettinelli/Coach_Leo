#!/usr/bin/env python3
"""
Extract DOC SWIM training-plan tables into one standalone LaTeX file.

Usage:
    python extract_docswim.py

Dependencies:
    pip install requests beautifulsoup4

Output:
    docswim_trainingsplaene.tex
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from html import unescape
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup, Tag

INDEX_URL = "https://docswim.de/trainingsplaene/"
OUTPUT_FILE = "docswim_trainingsplaene.tex"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (compatible; DOCSWIM-table-export/1.0; "
        "+https://docswim.de/trainingsplaene/)"
    )
}

TIMEOUT = 30
DELAY_SECONDS = 0.35


@dataclass
class TrainingPlan:
    number: int | None
    title: str
    url: str
    rows: list[list[str]]


def clean_text(value: str) -> str:
    value = unescape(value)
    value = value.replace("\xa0", " ")
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def latex_escape(text: str) -> str:
    replacements = {
        "\\": r"\textbackslash{}",
        "&": r"\&",
        "%": r"\%",
        "$": r"\$",
        "#": r"\#",
        "_": r"\_",
        "{": r"\{",
        "}": r"\}",
        "~": r"\textasciitilde{}",
        "^": r"\textasciicircum{}",
    }
    return "".join(replacements.get(ch, ch) for ch in text)


def normalize_table(table: Tag) -> list[list[str]]:
    """Convert an HTML table with rowspan/colspan into a rectangular grid."""
    grid: list[list[str | None]] = []
    spans: dict[tuple[int, int], str] = {}

    trs = table.find_all("tr")
    for r, tr in enumerate(trs):
        while len(grid) <= r:
            grid.append([])

        row: list[str | None] = []
        c = 0

        cells = tr.find_all(["td", "th"], recursive=False)
        for cell in cells:
            while (r, c) in spans:
                while len(row) <= c:
                    row.append(None)
                row[c] = spans[(r, c)]
                c += 1

            text = clean_text(cell.get_text(" ", strip=True))
            rowspan = int(cell.get("rowspan", 1) or 1)
            colspan = int(cell.get("colspan", 1) or 1)

            for dc in range(colspan):
                while len(row) <= c + dc:
                    row.append(None)
                row[c + dc] = text if dc == 0 else ""

            for dr in range(1, rowspan):
                for dc in range(colspan):
                    spans[(r + dr, c + dc)] = text if dc == 0 else ""

            c += colspan

        while (r, c) in spans:
            while len(row) <= c:
                row.append(None)
            row[c] = spans[(r, c)]
            c += 1

        grid[r] = row

    width = max((len(row) for row in grid), default=0)
    out = []
    for row in grid:
        values = [clean_text(x or "") for x in row]
        values += [""] * (width - len(values))
        out.append(values)
    return out


def looks_like_training_table(rows: list[list[str]]) -> bool:
    joined = " ".join(" ".join(row) for row in rows).lower()
    return (
        "strecke" in joined
        and "pause" in joined
        and "inhalt" in joined
        and "umfang" in joined
    )


def find_training_table(soup: BeautifulSoup) -> list[list[str]] | None:
    candidates = []
    for table in soup.find_all("table"):
        rows = normalize_table(table)
        if looks_like_training_table(rows):
            candidates.append(rows)

    if not candidates:
        return None

    # Usually there is exactly one relevant table. Prefer the largest.
    return max(candidates, key=lambda rows: sum(len("".join(r)) for r in rows))


def extract_number(title: str, url: str) -> int | None:
    for source in (title, url):
        m = re.search(r"trainingsplan\D*#?\s*0*(\d+)", source, flags=re.I)
        if m:
            return int(m.group(1))
    return None


def discover_plan_urls(session: requests.Session) -> list[str]:
    response = session.get(INDEX_URL, headers=HEADERS, timeout=TIMEOUT)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")

    urls = set()

    for a in soup.find_all("a", href=True):
        href = urljoin(INDEX_URL, a["href"])
        parsed = urlparse(href)

        if parsed.netloc not in {"docswim.de", "www.docswim.de"}:
            continue

        path = parsed.path.lower()

        # Article URLs containing "trainingsplan", excluding the index itself.
        if "trainingsplan" in path and path.rstrip("/") != "/trainingsplaene":
            urls.add(href.split("#", 1)[0])

    return sorted(urls)


def fetch_plan(session: requests.Session, url: str) -> TrainingPlan | None:
    response = session.get(url, headers=HEADERS, timeout=TIMEOUT)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")

    h1 = soup.find("h1")
    title = clean_text(h1.get_text(" ", strip=True)) if h1 else url

    rows = find_training_table(soup)
    if not rows:
        return None

    return TrainingPlan(
        number=extract_number(title, url),
        title=title,
        url=url,
        rows=rows,
    )


def find_header_row(rows: list[list[str]]) -> int | None:
    for i, row in enumerate(rows):
        joined = " ".join(row).lower()
        if "anzahl" in joined and "strecke" in joined and "inhalt" in joined:
            return i
    return None


def standardize_to_seven_columns(rows: list[list[str]]) -> list[list[str]]:
    """
    DOC SWIM tables are generally:
    Anzahl | x | Strecke | Pause | Inhalt | Intensität | Umfang

    Retain exactly seven columns. Extra columns are folded into Inhalt.
    """
    result = []
    for row in rows:
        row = list(row)
        if len(row) < 7:
            row += [""] * (7 - len(row))
        elif len(row) > 7:
            row = row[:4] + [" ".join(x for x in row[4:-2] if x)] + row[-2:]
        result.append(row[:7])
    return result


def useful_rows(rows: list[list[str]]) -> list[list[str]]:
    """Keep the workout portion, including the total row."""
    rows = standardize_to_seven_columns(rows)
    header_idx = find_header_row(rows)
    if header_idx is None:
        return rows

    data = rows[header_idx + 1 :]

    cleaned = []
    for row in data:
        joined = " ".join(row).strip().lower()

        # Remove empty spacer rows.
        if not joined:
            continue

        # Remove DOC SWIM branding rows embedded inside some tables.
        if "ein trainingsplan von" in joined or "doc swim" in joined and "www.docswim.de" in joined:
            continue

        cleaned.append(row)

        if "gesamtumfang" in joined:
            break

    return cleaned


def row_to_latex(row: list[str]) -> str:
    return " & ".join(latex_escape(cell) for cell in row) + r" \\"


def plan_to_latex(plan: TrainingPlan) -> str:
    title = latex_escape(plan.title)
    url = latex_escape(plan.url)
    rows = useful_rows(plan.rows)

    body = "\n".join(row_to_latex(row) for row in rows)

    return rf"""
\clearpage
\section*{{{title}}}
\noindent\texttt{{{url}}}

\begin{{longtable}}{{L{{1.0cm}} L{{0.45cm}} L{{1.35cm}} L{{1.6cm}} L{{7.2cm}} L{{1.5cm}} L{{1.3cm}}}}
\toprule
\textbf{{Anzahl}} & & \textbf{{Strecke (m)}} & \textbf{{Pause (sek)}} &
\textbf{{Inhalt}} & \textbf{{Intensität}} & \textbf{{Umfang}} \\
\midrule
\endfirsthead
\toprule
\textbf{{Anzahl}} & & \textbf{{Strecke (m)}} & \textbf{{Pause (sek)}} &
\textbf{{Inhalt}} & \textbf{{Intensität}} & \textbf{{Umfang}} \\
\midrule
\endhead
{body}
\bottomrule
\end{{longtable}}
"""


def write_latex(plans: list[TrainingPlan]) -> None:
    preamble = r"""\documentclass[11pt,a4paper]{article}
\usepackage[T1]{fontenc}
\usepackage[utf8]{inputenc}
\usepackage[ngerman]{babel}
\usepackage{longtable}
\usepackage{array}
\usepackage{booktabs}
\usepackage[margin=1.5cm]{geometry}
\usepackage[hidelinks]{hyperref}

\newcolumntype{L}[1]{>{\raggedright\arraybackslash}p{#1}}

\begin{document}
\section*{DOC SWIM Trainingspläne}
"""

    ending = "\n\\end{document}\n"

    content = preamble + "\n".join(plan_to_latex(p) for p in plans) + ending
    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        f.write(content)


def main() -> None:
    session = requests.Session()

    urls = discover_plan_urls(session)
    print(f"Gefundene Artikel-URLs: {len(urls)}")

    plans: list[TrainingPlan] = []
    skipped: list[str] = []

    for i, url in enumerate(urls, start=1):
        try:
            plan = fetch_plan(session, url)
            if plan is None:
                skipped.append(url)
                print(f"[{i}/{len(urls)}] keine Trainingstabelle: {url}")
            else:
                plans.append(plan)
                print(
                    f"[{i}/{len(urls)}] OK: "
                    f"{plan.number if plan.number is not None else '?'} - {plan.title}"
                )
        except requests.RequestException as exc:
            skipped.append(url)
            print(f"[{i}/{len(urls)}] FEHLER: {url}: {exc}")

        time.sleep(DELAY_SECONDS)

    plans.sort(
        key=lambda p: (
            p.number is None,
            p.number if p.number is not None else 999999,
            p.title,
        )
    )

    write_latex(plans)

    print()
    print(f"Exportiert: {len(plans)} Tabellen")
    print(f"Datei: {OUTPUT_FILE}")

    if skipped:
        print(f"Übersprungen/fehlgeschlagen: {len(skipped)}")
        with open("docswim_skipped.txt", "w", encoding="utf-8") as f:
            f.write("\n".join(skipped) + "\n")
        print("Details: docswim_skipped.txt")


if __name__ == "__main__":
    main()
