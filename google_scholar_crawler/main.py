"""Refresh the curated Jekyll data without dropping papers on partial responses."""
import argparse
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "_data/papers.json"
PROFILE = "6IXZ2uMAAAAJ"
AUTHOR = "Yuxuan Liu"
SCHOLAR = "https://scholar.google.com/citations"
EXCLUDED = {PROFILE + ":u-x6o8ySG0sC"}
ARXIV = r"\d{2}(?:0[1-9]|1[0-2])\.\d{4,5}"
SESSION = requests.Session()
SESSION.headers["User-Agent"] = "Academic homepage sync (+https://xuansenpa1.github.io/)"
SESSION.mount("https://", HTTPAdapter(max_retries=Retry(
    total=2, backoff_factor=2, status_forcelist=[502, 503, 504],
    respect_retry_after_header=False,
)))


def report(message, warning=False):
    print(("::warning::" if warning else "") + message, flush=True)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
            print("- " + message, file=out)


def fetch(url, params):
    try:
        response = SESSION.get(url, params=params, timeout=(8, 25))
    except requests.RequestException as exc:
        raise RuntimeError(f"{urlparse(url).hostname}: {type(exc).__name__}") from None
    if response.status_code != 200 or "/sorry/" in response.url:
        raise RuntimeError(f"{urlparse(url).hostname}: HTTP {response.status_code} or verification page")
    return response.content


def profile(snapshot):
    start = 0
    rows = {}
    while True:
        params = dict(user=PROFILE, hl="en", pagesize=100, sortby="pubdate")
        if start:
            params["cstart"] = start
        raw = snapshot.read_bytes() if snapshot else fetch(SCHOLAR, params)
        soup = BeautifulSoup(raw, "html.parser")
        if not start:
            name = soup.select_one("#gsc_prf_in")
            if not name or name.get_text(strip=True) != AUTHOR:
                raise RuntimeError("Expected Scholar profile not returned")
            total = soup.select_one("#gsc_rsb_st td.gsc_rsb_std")
            citations = int(total.get_text(strip=True)) if total else None
        batch = soup.select("tr.gsc_a_tr")
        if not batch:
            raise RuntimeError("Empty Scholar result")
        for row in batch:
            link = row.select_one("a.gsc_a_at")
            meta = row.select("div.gs_gray")
            if not link or len(meta) < 2:
                raise RuntimeError("Unrecognized Scholar row")
            query = parse_qs(urlparse(link["href"]).query)
            key = query.get("citation_for_view", [""])[0]
            if not key.startswith(PROFILE + ":") or key in rows:
                raise RuntimeError("Unexpected profile or repeated page")
            count = row.select_one("td.gsc_a_c a")
            n = re.match(r"\d+", count.get_text(strip=True)) if count else None
            url = f"{SCHOLAR}?view_op=view_citation&hl=en&user={PROFILE}&citation_for_view={key}"
            rows[key] = dict(id=key, title=link.get_text(" ", strip=True),
                             authors=meta[0].get_text(" ", strip=True),
                             venue=meta[1].get_text(" ", strip=True),
                             year=row.select_one("td.gsc_a_y").get_text(strip=True),
                             citations=int(n[0]) if n else 0, url=url, scholar_url=url)
        more = soup.select_one("#gsc_bpf_more")
        if (more and more.has_attr("disabled")) or (not more and len(batch) < 100):
            return list(rows.values()), citations
        if snapshot or start >= 1900:
            raise RuntimeError("Incomplete profile; refusing to publish a partial snapshot")
        start += len(batch)


def normalize(text):
    return re.sub(r"[\W_]+", "", text.casefold())


def venue_of(text):
    # Only explicit venue/year pairs; never promote a submission or guess Findings.
    match = re.fullmatch(
        r"(?:(Findings of )?(ICLR|AAAI|ICML|NeurIPS|ACL|EMNLP|NAACL|COLM|KDD|IJCAI|CVPR|ICCV|ECCV|SIGIR|WWW|ICSE|EACL))"
        r"(?: Findings)?[ ,\-]+(20\d\d)(?:\s*,\s*20\d\d)?", text, re.I)
    if not match:
        return None
    conf = match[2].upper()
    conf = "NeurIPS" if conf == "NEURIPS" else conf
    prefix = "Findings of " if "findings" in text.lower() else ""
    return f"{prefix}{conf}, {match[3]}"


def arxiv_metadata(ids):
    xml = fetch("https://export.arxiv.org/api/query",
                {"id_list": ",".join(ids), "max_results": len(ids)})
    feed = ET.fromstring(xml)
    result = {}
    for entry in feed.findall("{*}entry"):
        aid = entry.findtext("{*}id").split("/")[-1].split("v")[0]
        authors = [a.text.strip() for a in entry.findall("{*}author/{*}name")]
        result[aid] = dict(arxiv=aid, title=" ".join(entry.findtext("{*}title").split()),
                           authors=authors)
    return result


def merge(papers, rows, month):
    by_id = {p["scholar_id"]: p for p in papers if p.get("scholar_id")}
    by_arxiv = {p["arxiv"]: p for p in papers}
    by_title = {normalize(p["title"]): p for p in papers}
    pending = {}
    for row in rows:
        title = normalize(row["title"])
        if row["id"] in EXCLUDED or title.startswith("exploringconceptnetknowledge"):
            continue
        match = re.search(r"arxiv:\s*(" + ARXIV + r")", row["venue"], re.I)
        aid = match[1] if match else None
        paper = by_id.get(row["id"]) or by_arxiv.get(aid) or by_title.get(title)
        venue = venue_of(row["venue"])
        if paper:
            if (aid and aid != paper["arxiv"]) or (not aid and title != normalize(paper["title"])):
                report("Conflicting Scholar metadata: " + row["id"], True)
                continue
            # Owner-confirmed arXiv papers can precede their Scholar entry.
            if not paper.get("scholar_id"):
                if title != normalize(paper["title"]):
                    report("Review title before linking " + paper["arxiv"], True)
                    continue
                paper["scholar_id"] = row["id"]
                by_id[row["id"]] = paper
                report("Linked Scholar record for " + paper["arxiv"])
            if venue and not paper.get("venue"):
                paper.update(venue=venue, accepted=month)
            elif venue and venue not in (paper["venue"], paper["venue"].removeprefix("Findings of ")):
                report("Review venue change for " + paper["arxiv"], True)
            continue
        if not aid:
            report("Review new record without a verified arXiv ID: " + row["id"], True)
            continue
        pending[aid] = row

    if pending:
        metadata = arxiv_metadata(pending)
        for aid, row in pending.items():
            paper = metadata.get(aid)
            if (not paper or paper["authors"].count(AUTHOR) != 1
                    or normalize(paper["title"]) != normalize(row["title"])):
                report("Unverified title or author; skipped " + aid, True)
                continue
            paper["scholar_id"] = row["id"]
            papers.append(paper)
            report("Added arXiv:" + aid)


def arxiv_fallback(papers, month):
    """Only an existing, identified paper can be promoted without Scholar."""
    raw = fetch("https://export.arxiv.org/api/query", {
        "search_query": f'au:"{AUTHOR}" AND cat:cs.*',
        "sortBy": "submittedDate", "sortOrder": "descending", "max_results": 50,
    })
    known = {p["arxiv"]: p for p in papers}
    coauthors = {a for p in papers for a in p["authors"]} - {AUTHOR}
    checked = 0
    for entry in ET.fromstring(raw).findall("{*}entry"):
        aid = entry.findtext("{*}id", "").split("/")[-1].split("v")[0]
        names = [a.text.strip() for a in entry.findall("{*}author/{*}name")]
        if not re.fullmatch(ARXIV, aid) or names.count(AUTHOR) != 1:
            continue
        paper = known.get(aid)
        if not paper:
            if len(coauthors.intersection(names)) >= 2:
                report(f"Candidate only, not published: https://arxiv.org/abs/{aid}", True)
            continue
        if names != paper["authors"]:
            report("Review changed byline: " + aid, True)
            continue
        checked += 1
        if paper.get("venue"):
            continue
        comment = " ".join(entry.findtext("{*}comment", "").split())
        match = re.search(
            r"(?:^|[.;] )Accepted (?:at|to|by|for) (?:the )?((?:Findings of )?[A-Za-z]+)"
            r"[ -](?:20)?(\d\d)(?=$|[.,;]| \(Main (?:Technical )?Track\))", comment, re.I)
        if match and not re.search(r"workshop|withdrawn|retracted|non.archival", comment, re.I):
            venue = venue_of(f"{match[1]} 20{match[2]}")
            if venue:
                paper.update(venue=venue, accepted=month)
                report(f"Confirmed {aid} via arXiv comment: {venue}")
    if not checked:
        raise RuntimeError("No known papers matched the arXiv feed")
    report(f"Fallback: checked {checked} existing bylines on arXiv. No new Scholar records or metrics fetched.")


def arrange(papers):
    if not papers or len({p["arxiv"] for p in papers}) != len(papers):
        raise ValueError("Empty catalog or duplicate arXiv ID")
    scholar_ids = [p["scholar_id"] for p in papers if p.get("scholar_id")]
    if len(set(scholar_ids)) != len(scholar_ids):
        raise ValueError("Duplicate Scholar ID")
    for p in papers:
        if not re.fullmatch(ARXIV, p["arxiv"]) or p["authors"].count(AUTHOR) != 1:
            raise ValueError("Invalid paper or author list")
        if p.get("scholar_id") in EXCLUDED or normalize(p["title"]).startswith("exploringconceptnetknowledge"):
            raise ValueError("Excluded article in catalog")
        if bool(p.get("venue")) != bool(p.get("accepted")):
            raise ValueError("Conference and acceptance month must be supplied together")
        if p.get("code") and not re.fullmatch(r"https://github\.com/[\w.-]+/[\w.-]+/?", p["code"]):
            raise ValueError("Invalid code URL")
        if any(x in str(p) for x in ("{{", "{%", "{:")):
            raise ValueError("Unsafe template markup")
        p["news_month"] = p.get("accepted") or "20" + p["arxiv"][:2] + "-" + p["arxiv"][2:4]
        datetime.strptime(p["news_month"], "%Y-%m")

    # Stable secondary sort: later month, then later submission within a month.
    papers.sort(key=lambda p: (p["news_month"], bool(p.get("venue")), p["arxiv"]), reverse=True)
    def order(p):
        rank = p["authors"].index(AUTHOR)
        return (rank != 0, not p.get("venue"), rank)
    for i, paper in enumerate(sorted(papers, key=order)):
        paper["publication_order"] = i


def save_stats(rows, total, directory):
    if total is None:
        return
    now = datetime.now(timezone.utc).isoformat()
    stats = {r["id"]: {"num_citations": r["citations"]} for r in rows}
    directory.mkdir(exist_ok=True)
    for name, data in {
        "gs_data": dict(name=AUTHOR, citedby=total, updated=now, publications=stats),
        "gs_data_shieldsio": dict(schemaVersion=1, label="citations", message=str(total)),
        "gs_publications": dict(updated=now, publications=rows),
    }.items():
        (directory / (name + ".json")).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--snapshot", type=Path, help="Saved public Scholar profile HTML")
    group.add_argument("--sort-only", action="store_true")
    parser.add_argument("--stats", type=Path)
    args = parser.parse_args()
    papers = json.loads(DATA.read_text())
    arrange(papers)
    if not args.sort_only:
        month = datetime.now(timezone.utc).strftime("%Y-%m")
        try:
            rows, total = profile(args.snapshot)
        except RuntimeError as exc:
            if args.snapshot:
                raise
            report(f"Scholar unavailable ({exc}); checking arXiv only.", True)
            arxiv_fallback(papers, month)
        else:
            known = {p["scholar_id"] for p in papers if p.get("scholar_id")}
            if len(known.intersection(r["id"] for r in rows)) < len(known) * 0.7:
                raise RuntimeError("Profile overlap below 70%; check for a partial or wrong profile")
            merge(papers, rows, month)
            if args.stats:
                save_stats(rows, total, args.stats)
            report(f"Fetched {len(rows)} Scholar records; {len(papers)} homepage publications.")
        arrange(papers)
    content = json.dumps(papers, ensure_ascii=False, indent=2) + "\n"
    if content != DATA.read_text():
        DATA.write_text(content)
        report("Updated homepage data.")
    else:
        report("No homepage changes.")


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, ET.ParseError) as exc:
        report(f"Sync unavailable: {exc}. Keeping last good data.", True)
        sys.exit(1)
