"""Offline benchmark of synthetic ACM listings. Run from the repository root.

Union observed edge endpoints by DOI across both simple graphs. Use the last
record in GML traversal order (snowball overrides base), including its literal
abstract unless absent or NoAbstract. Missing access gets no badge, which both
parsers interpret as CLOSED, not evidence that the publication is paywalled.
Proceedings links aren't exposed by this listing format. Use sorted profile
URLs as proxy byline order. Assign each DOI once to its first sorted base
author (otherwise first observed author), in DOI order, up to 20 per page.

Simple edges can overwrite earlier collaborations. Solo papers, full bylines,
original order, repeated appearances and pagination cannot be recovered.
Rebuilding all pairs can restore or introduce edges absent from the GML.
Markup models the extraction fields only, omitting site chrome and scripts.
This measures warm offline throughput, not live ACM or full crawl latency.
"""
import argparse
from collections import Counter, defaultdict
import gc
from hashlib import sha256
from html import escape
from importlib.metadata import distributions
import json
import os
from pathlib import Path
import platform
import random
import statistics
import subprocess
import sys
from time import perf_counter_ns

import networkx as nx
from lxml import etree

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from generate_graph.snowball import parse_publications_bs4, parse_publications
from generate_graph.utils import expand_graph

PARSERS = {"bs4": parse_publications_bs4, "lxml": parse_publications}
SEED = 1729
WARMUPS = 3
BADGES = {
    "OPEN": "through an open access license",
    "PUBLIC": "through a public access license",
    "FREE": "for free",
    "CLOSED": "", "unknown": "",
}


def listing(info, authors, names):
    links = "".join(
        f'<li><a href="{escape(url.removeprefix("https://dl.acm.org"))}">'
        f'<span>{escape(names[url])}</span></a></li>' for url in authors
    )
    badge = BADGES[info[5]] if len(info) == 6 else ""
    if badge:
        badge = f'<div title="This content is available {badge}"></div>'
    abstract = ""
    if len(info) == 6 and info[4] != "NoAbstract":
        abstract = f'<div class="issue-item__abstract"><p>{escape(info[4])}</p></div>'
    return f"""<li class="search__item issue-item-container">
    <div class="issue-item">
      <h5 class="issue-item__title"><a href="/doi/abs/{escape(info[0])}">{escape(info[1])}</a></h5>
      <ul title="list of authors">{links}</ul>
      {badge}{abstract}
    </div></li>"""


def fixtures():
    authors = defaultdict(set)
    names, records, hashes = {}, {}, {}
    for filename in ("chiwork_base.gml", "chiwork_snowball_abstracts.gml"):
        path = ROOT / "data" / filename
        hashes[filename] = sha256(path.read_bytes()).hexdigest()
        graph = nx.read_gml(path)
        if not names:
            seeds = set(graph)
        names.update(nx.get_node_attributes(graph, "authorname"))
        for a, b, info in graph.edges(data="paperinfo"):
            authors[info[0]].update((a, b))
            records[info[0]] = info

    groups = defaultdict(list)
    for doi, urls in sorted(authors.items()):
        owner = min(urls & seeds or urls)
        groups[owner].append(listing(records[doi], sorted(urls), names))
    pages = []
    for owner, items in sorted(groups.items()):
        for start in range(0, len(items), 20):
            pages.append('<html><body><ul class="rlist results-list">' +
                         "\n".join(items[start:start + 20]) + '</ul></body></html>')
    return tuple(pages), {
        "dataset_sha256": hashes, "pages": len(pages), "listings": len(records),
        "html_sha256": sha256("".join(pages).encode()).hexdigest(),
        "access": Counter(i[5] if len(i) == 6 else "unknown" for i in records.values()),
        "author_counts": Counter(map(len, authors.values())),
        "abstract_characters": sum(len(i[4]) for i in records.values()
                                   if len(i) == 6 and i[4] != "NoAbstract"),
    }


def validate(pages, workload):
    left, right = nx.Graph(), nx.Graph()
    dois = set()
    for index, page in enumerate(pages, 1):
        original = parse_publications_bs4(page)
        optimized = parse_publications(page)
        if original != optimized:
            raise ValueError(f"Ordered output or metadata differs on page {index}")
        dois.update(info[0] for pair, info in original[1])
        expand_graph(left, *original)
        expand_graph(right, *optimized)
    if len(dois) != workload["listings"]:
        raise ValueError("Incomplete DOI coverage")
    if (not nx.utils.graphs_equal(left, right)
            or list(left.nodes(data=True)) != list(right.nodes(data=True))
            or list(left.edges(data=True)) != list(right.edges(data=True))
            or any(list(left[n]) != list(right[n]) for n in left)):
        raise ValueError("Graph contents or ordering differ")
    workload.update(nodes=len(left), edges=left.number_of_edges())


def measure(parser, pages, build):
    gc.collect()  # Clear cycles between trials. Automatic GC stays enabled.
    start = perf_counter_ns()
    if build:
        graph = nx.Graph()
        for page in pages:
            expand_graph(graph, *parser(page))
    else:
        for page in pages:
            parser(page)
    return perf_counter_ns() - start


def summarize(rows, workload):
    result = {}
    for name in PARSERS:
        times = [row[name] / 1e6 for row in rows]
        median = statistics.median(times)
        result[name] = dict(median_ms=median, mean_ms=statistics.mean(times),
                            sample_sd_ms=statistics.stdev(times),
                            pages_s=1000 * workload["pages"] / median,
                            listings_s=1000 * workload["listings"] / median)
    ratio = result["bs4"]["median_ms"] / result["lxml"]["median_ms"]
    result.update(speedup=ratio, reduction_pct=100 * (1 - 1 / ratio))
    return result


def environment():
    hardware = dict(platform=platform.platform(), machine=platform.machine(),
                    processor=platform.processor(), logical_cpus=os.cpu_count())
    if sys.platform == "darwin":
        for key in ("machdep.cpu.brand_string", "hw.memsize", "hw.physicalcpu"):
            hardware[key] = subprocess.run(["sysctl", "-n", key], capture_output=True,
                                           text=True).stdout.strip() or "unavailable"
    return dict(hardware=hardware, python=sys.version, libxml2=etree.LIBXML_VERSION,
                packages={d.metadata["Name"]: d.version for d in distributions()})


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--iterations", type=int, default=30)
    args = cli.parse_args()
    if args.iterations < 2:
        cli.error("sample standard deviation requires at least two iterations")
    pages, workload = fixtures()
    validate(pages, workload)
    report = dict(environment=environment(), workload=workload, seed=SEED,
                  iterations=args.iterations, warmups=WARMUPS, scenarios={},
                  methodology=__doc__, comparison_basis="median full corpus time")
    rng = random.Random(SEED)
    print(f"Validated {len(pages)} pages, {workload['listings']} listings. "
          f"{WARMUPS} warm-ups + {args.iterations} measured runs per case.", flush=True)
    print("Scenario     Parser   Median ms   Mean ms    SD ms    Pages/s   Listings/s   Speedup   Saved")
    for label, build in (("Parse", False), ("Parse+graph", True)):
        rows = []
        for _ in range(WARMUPS + args.iterations):
            order = rng.sample(list(PARSERS), len(PARSERS))
            rows.append({name: measure(PARSERS[name], pages, build) for name in order})
        stats = summarize(rows[WARMUPS:], workload)
        report["scenarios"][label] = dict(warmup_ns=rows[:WARMUPS], measured_ns=rows[WARMUPS:],
                                          statistics=stats, order="keys in each trial")
        for name in PARSERS:
            s = stats[name]
            comparison = (f"{stats['speedup']:8.2f}x {stats['reduction_pct']:6.1f}%"
                          if name == "lxml" else "       --      --")
            print(f"{label:12} {name:6} {s['median_ms']:10.2f} {s['mean_ms']:9.2f} "
                  f"{s['sample_sd_ms']:8.2f} {s['pages_s']:10.1f} {s['listings_s']:12.1f} "
                  f"{comparison}", flush=True)
    Path(__file__).with_name("results.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
