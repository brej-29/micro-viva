"""Collect published papers together with what their real reviewers wrote about them.

F1000Research, Wellcome Open Research and their sister journals publish every version of a paper
and every review. PubMed Central keeps the first version, the one the reviewers read, so nothing in
the text has been changed yet to answer them. All of it is CC BY. Source of the files: the PMC Open
Access Subset of the US National Library of Medicine.

    python -m bench.papers
"""

from __future__ import annotations

import argparse
import json
import random
import re
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

BUCKET = "https://pmc-oa-opendata.s3.amazonaws.com"
JOURNALS = re.compile(r"F1000Res|Wellcome Open|Gates Open|HRB Open|Open Res Eur")
OUT = Path(__file__).parent / "data" / "papers.json"
SIZE = (12_000, 60_000)  # characters of body text, so that a small model can read all of it


def words(node: ET.Element | None) -> str:
    return " ".join("".join(node.itertext()).split()) if node is not None else ""


def section(node: ET.Element) -> list[str]:
    """Headings, paragraphs, lists and tables, as Markdown."""
    out: list[str] = []
    for child in node:
        if child.tag == "title":
            out.append(f"## {words(child)}")
        elif child.tag == "p":
            out.append(words(child))
        elif child.tag == "tr":
            out.append("| " + " | ".join(words(c) for c in child) + " |")
        elif child.tag in ("fig", "caption"):
            out.append(words(child))
        elif child.tag not in ("label", "disp-formula", "graphic", "object-id"):
            out += section(child)
    return [t for t in out if t.strip("| ")]


def parse(id: int, xml: bytes) -> dict | None:
    root = ET.fromstring(xml)
    front, body = root.find("front/article-meta"), root.find("body")
    if front is None or body is None or root.get("article-type") != "research-article":
        return None
    doi = words(front.find("article-id[@pub-id-type='doi']"))
    abstract = front.find("abstract")
    text = "\n\n".join(section(body))
    if not doi.endswith(".1") or abstract is None or not SIZE[0] <= len(text) <= SIZE[1]:
        return None
    reviews = []
    for sub in root.iterfind("sub-article"):
        if sub.get("article-type") != "reviewer-report":
            continue
        links = [v for r in sub.iter("related-article") for k, v in r.attrib.items() if "href" in k]
        if doi in links and sub.find("body") is not None:
            verdict = " ".join(words(v) for v in sub.iter("meta-value"))
            reviews.append({"verdict": verdict, "text": words(sub.find("body"))})
    # Papers every reviewer waved through have few questions to compare with.
    if len(reviews) < 2 or all(r["verdict"] == "approve" for r in reviews):
        return None
    return {
        "id": f"PMC{id}",
        "doi": doi,
        "title": words(front.find("title-group/article-title")),
        "abstract": "\n\n".join(section(abstract)),
        "text": text,
        "reviews": reviews,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--want", type=int, default=40)
    ap.add_argument("--seed", type=int, default=5)
    ap.add_argument("--look", type=int, default=110_000, help="how many random ids to try")
    ap.add_argument("--out", type=Path, default=OUT)
    args = ap.parse_args()
    ids = random.Random(args.seed).sample(range(9_800_000, 12_600_000), args.look)

    def get(path: str) -> bytes:
        with urllib.request.urlopen(f"{BUCKET}/{path}", timeout=15) as r:
            return r.read()

    def look(id: int) -> dict | None:
        try:
            d = json.loads(get(f"metadata/PMC{id}.1.json"))
            if d["license_code"] != "CC BY" or not JOURNALS.search(d["citation"] or ""):
                return None
            return parse(id, get(f"PMC{id}.1/PMC{id}.1.xml"))
        except (OSError, ET.ParseError, KeyError, ValueError):
            return None

    papers: list[dict] = []
    with ThreadPoolExecutor(64) as pool:
        for paper in pool.map(look, ids):  # in the order drawn, so nothing is hand-picked
            if paper and len(papers) < args.want:
                papers.append(paper)
    args.out.parent.mkdir(exist_ok=True)
    args.out.write_text(json.dumps(papers, ensure_ascii=False, indent=1))
    for p in papers:
        print(p["id"], len(p["text"]), [r["verdict"] for r in p["reviews"]], p["title"][:90])


if __name__ == "__main__":
    main()
