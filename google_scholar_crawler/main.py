"""Refresh the curated Jekyll data without dropping papers on partial responses."""
import argparse
import json
import os
import re
import sys
import time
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
# Owner-confirmed homonyms. Ignore even if the coauthor network grows.
EXCLUDED_ARXIV = {"2612.22564", "2609.19969"}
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
    target = urlparse(response.url)
    challenge = "/sorry/" in target.path or (url == SCHOLAR and any(
        token in response.content.lower() for token in
        (b"unusual traffic", b'id="captcha-form"', b"automated queries", b"g-recaptcha")))
    if response.status_code != 200 or challenge:
        # Never log verification URLs, tokens, IPs or response bodies.
        statuses = " -> ".join(str(r.status_code) for r in [*response.history, response])
        reason = "verification or automated traffic notice" if challenge else "no challenge detected"
        raise RuntimeError(f"{target.hostname}: HTTP {statuses}, {reason}")
    return response.content


def profile(snapshot):
    # robots.txt permits /citations?user= but not cstart pagination.
    params = dict(user=PROFILE, hl="en", pagesize=100)
    raw = snapshot.read_bytes() if snapshot else fetch(SCHOLAR, params)
    rows = {}
    soup = BeautifulSoup(raw, "html.parser")
    name = soup.select_one("#gsc_prf_in")
    if not name or name.get_text(strip=True) != AUTHOR:
        raise RuntimeError("Expected Scholar profile not returned")
    total = soup.select_one("#gsc_rsb_st td.gsc_rsb_std")
    citations = int(total.get_text(strip=True).replace(",", "")) if total else None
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
    if (more and not more.has_attr("disabled")) or (not more and len(batch) >= 100):
        raise RuntimeError("Incomplete Scholar profile; use a complete saved snapshot")
    return list(rows.values()), citations


def normalize(text):
    return re.sub(r"[\W_]+", "", text.casefold())


def excluded(aid, title):
    return aid in EXCLUDED_ARXIV or normalize(title).startswith((
        "exploringconceptnetknowledge", "4dcodearena", "deepseekv41flashpushingthelimits",
    ))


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


def arxiv_feed(params):
    raw = fetch("https://export.arxiv.org/api/query", params)
    result = {}
    for entry in ET.fromstring(raw).findall("{*}entry"):
        aid = entry.findtext("{*}id", "").split("/")[-1].split("v")[0]
        title = " ".join(entry.findtext("{*}title", "").split())
        names = [" ".join(a.text.split()) for a in entry.findall("{*}author/{*}name") if a.text]
        if not re.fullmatch(ARXIV, aid) or not title or not names:
            raise RuntimeError("Malformed arXiv result")
        comment = " ".join(entry.findtext("{*}comment", "").split())
        summary = entry.findtext("{*}summary", "")
        if re.search(r"\b(withdrawn|retracted)\b", comment + " " + summary[:100], re.I):
            report("Skipped withdrawn or retracted record " + aid, True)
            continue
        result[aid] = (dict(arxiv=aid, title=title, authors=names), comment)
    if not result:
        raise RuntimeError("No usable arXiv records")
    return result


def link_scholar(papers, rows, month):
    by_id = {p["scholar_id"]: p for p in papers if p.get("scholar_id")}
    by_arxiv = {p["arxiv"]: p for p in papers}
    by_title = {normalize(p["title"]): p for p in papers}
    pending = {}
    blocked = set()
    for row in rows:
        title = normalize(row["title"])
        match = re.search(r"arxiv:\s*(" + ARXIV + r")", row["venue"], re.I)
        aid = match[1] if match else None
        if row["id"] in EXCLUDED or excluded(aid, row["title"]):
            continue
        paper = by_id.get(row["id"]) or by_arxiv.get(aid) or by_title.get(title)
        venue = venue_of(row["venue"])
        if paper:
            if (aid and aid != paper["arxiv"]) or (not aid and title != normalize(paper["title"])):
                if aid:
                    blocked.add(aid)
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
        if aid in pending and title != normalize(pending[aid]["title"]):
            blocked.add(aid)
            report("Conflicting Scholar titles: " + aid, True)
        pending[aid] = row
    return pending, blocked


def merge_feed(papers, feed, pending, blocked, month, approve):
    known = {p["arxiv"]: p for p in papers}
    titles = {normalize(p["title"]) for p in papers}
    # Do not let an automatic match bootstrap its own network of homonyms.
    coauthors = {a for p in papers if not p.get("auto_added") for a in p["authors"]} - {AUTHOR}
    review = []
    added = checked = 0
    for aid, (record, comment) in feed.items():
        names = record["authors"]
        title = normalize(record["title"])
        row = pending.get(aid)
        if excluded(aid, record["title"]) or aid in blocked:
            continue
        if names.count(AUTHOR) != 1:
            if row or AUTHOR in names or aid in known:
                report("Review ambiguous or missing full name: " + aid, True)
            continue
        paper = known.get(aid)
        if paper:
            if names != paper["authors"]:
                report("Review changed byline: " + aid, True)
                continue
            checked += 1
            if aid == approve:
                paper.pop("auto_added", None)
        else:
            if title in titles or (row and title != normalize(row["title"])):
                report("Review duplicate or conflicting title: " + aid, True)
                continue
            matches = sorted(coauthors.intersection(names))
            if len(matches) < 3 and aid != approve:
                review.append((aid, record["title"], matches))
                continue
            paper = record.copy()
            if aid != approve:
                paper["auto_added"] = True
            if row:
                paper["scholar_id"] = row["id"]
            papers.append(paper)
            known[aid] = paper
            titles.add(title)
            added += 1
            reason = "owner approved" if aid == approve else f"{len(matches)} known coauthors"
            report(f"Added https://arxiv.org/abs/{aid} to Publications and News ({reason}).")
        if paper.get("venue"):
            continue
        venue = venue_of(row["venue"]) if row else None
        match = re.search(
            r"(?:^|[.;] )Accepted (?:at|to|by|for) (?:the )?((?:Findings of )?[A-Za-z]+)"
            r"[ -](?:20)?(\d\d)(?=$|[.,;]| \(Main (?:Technical )?Track\))", comment, re.I)
        if match and not re.search(r"workshop|withdrawn|retracted|non.archival", comment, re.I):
            venue = venue or venue_of(f"{match[1]} 20{match[2]}")
        if venue:
            paper.update(venue=venue, accepted=month)
            report(f"Confirmed {aid}: {venue}")
    if approve and (approve not in feed or approve not in known or known[approve].get("auto_added")):
        raise RuntimeError("Approval not applied; verify the ID, title and full author list")
    report(f"arXiv: {checked} existing bylines verified, {added} new, {len(review)} held for review.")
    if review:
        report("Not published. To confirm one paper, use Run workflow → approve_arxiv with its numeric ID.")
        for aid, title, matches in sorted(review, key=lambda r: -len(r[2])):
            label = title.replace("`", "'")
            shared = ", ".join(matches).replace("`", "'") or "none"
            report(f"[{aid}](https://arxiv.org/abs/{aid}) — `{label}` (known coauthors: `{shared}`)")


def arrange(papers):
    if not papers or len({p["arxiv"] for p in papers}) != len(papers):
        raise ValueError("Empty catalog or duplicate arXiv ID")
    scholar_ids = [p["scholar_id"] for p in papers if p.get("scholar_id")]
    if len(set(scholar_ids)) != len(scholar_ids):
        raise ValueError("Duplicate Scholar ID")
    for p in papers:
        if not re.fullmatch(ARXIV, p["arxiv"]) or p["authors"].count(AUTHOR) != 1:
            raise ValueError("Invalid paper or author list")
        if p.get("scholar_id") in EXCLUDED or excluded(p["arxiv"], p["title"]):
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


def refresh(papers, args):
    month = datetime.now(timezone.utc).strftime("%Y-%m")
    rows = []
    try:
        rows, total = profile(args.snapshot)
        known = {p["scholar_id"] for p in papers if p.get("scholar_id")}
        if len(known.intersection(r["id"] for r in rows)) < len(known) * 0.7:
            raise RuntimeError("Profile overlap below 70%")
    except (RuntimeError, ValueError, KeyError, AttributeError) as exc:
        if args.snapshot:
            raise
        rows = []
        reason = str(exc) if isinstance(exc, RuntimeError) else "unrecognized profile HTML"
        report(f"Scholar unavailable ({reason}); keeping previous Scholar statistics.", True)
    else:
        report(f"Verified {len(rows)} Scholar records.")
        if args.stats:
            save_stats(rows, total, args.stats)

    pending, blocked = link_scholar(papers, rows, month)
    feed = {}
    # A successful but stale Scholar profile must not suppress arXiv discovery.
    if not args.snapshot:
        try:
            feed = arxiv_feed({
                "search_query": f'au:"{AUTHOR}" AND cat:cs.*',
                "sortBy": "submittedDate", "sortOrder": "descending", "max_results": 50,
            })
        except (RuntimeError, ET.ParseError) as exc:
            report(f"arXiv discovery unavailable: {exc}", True)
            if not rows and not args.approve_arxiv:
                raise RuntimeError("Both sources unavailable") from exc
    requested = set(pending) - blocked
    if args.approve_arxiv:
        requested.add(args.approve_arxiv)
    missing = requested - feed.keys()
    if missing:
        if not args.snapshot:
            time.sleep(3)  # arXiv API request spacing
        try:
            extra = arxiv_feed({"id_list": ",".join(sorted(missing)), "max_results": len(missing)})
            feed.update({aid: extra[aid] for aid in missing if aid in extra})
        except (RuntimeError, ET.ParseError) as exc:
            report(f"arXiv detail lookup unavailable: {exc}", True)
        for aid in sorted(missing - feed.keys()):
            report("Missing arXiv metadata: " + aid, True)
    merge_feed(papers, feed, pending, blocked, month, args.approve_arxiv)
    report(f"Homepage: {len(papers)} publications.")


def main():
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--snapshot", type=Path, help="Saved public Scholar profile HTML")
    group.add_argument("--sort-only", action="store_true")
    parser.add_argument("--stats", type=Path)
    parser.add_argument("--approve-arxiv", help="Confirm one arXiv ID despite low coauthor overlap")
    args = parser.parse_args()
    if args.approve_arxiv and (args.sort_only or not re.fullmatch(ARXIV, args.approve_arxiv)):
        parser.error("Specify one unversioned numeric arXiv ID for a sync")
    if args.approve_arxiv in EXCLUDED_ARXIV:
        parser.error("This arXiv ID belongs to another author")
    papers = json.loads(DATA.read_text())
    arrange(papers)
    if not args.sort_only:
        refresh(papers, args)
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
