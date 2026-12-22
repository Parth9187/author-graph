# author-graph
## Overview
This project builds a graph of co‑author relationships for the CHIWORK conferences and then expands that network using “snowball” crawling on each author’s profile. The resulting graph can be visualised, analysed and enriched with additional information such as author email addresses.

## Key Components

### Scraping Conference Proceedings

The function `crawl_proceedings` (`src/generate_graph/proceedings_base.py`) fetches a CHIWORK proceedings page with `requests` and parses it using BeautifulSoup. It collects all paper listings, optionally filters for open/free access, and extracts authors and paper metadata via `extract_nodes_edges`.

``` python
from generate_graph.proceedings_base import crawl_proceedings

# Build nodes and edges for CHIWORK 2023 proceedings
nodes, edges, doi_url = crawl_proceedings(
    "https://dl.acm.org/doi/proceedings/10.1145/3596671",
    base_url_addon="https://dl.acm.org",
    open_access=False
)
```

### Building the Base Graph

The base graph is then built with NetworkX. The helper `expand_graph` (`src/generate_graph/utils.py`) takes nodes and edges, adds authors as nodes (with names as attributes), and inserts co-author edges containing paper details.

``` python
import networkx as nx
from generate_graph.utils import expand_graph

# start with an empty graph
g = nx.Graph()

# add nodes and edges obtained from crawl_proceedings
expand_graph(g, nodes, edges)

# write to disk for later use
nx.write_gml(g, "data/chiwork_base.gml")
```

### Extracting Nodes and Edges from Papers

`extract_nodes_edges` (`src/generate_graph/build_nodes_edges.py`) parses each HTML listing: grabs the title, DOI, access status, and assembles author nodes and co-author tuples.

**Collecting Metadata (Emails)**
`build_author_emails_store.ipynb` maps authors to email addresses. It loads the graph from GML, builds PDF URLs, downloads them with requests, and uses PyPDF2 to extract emails (ACM addresses filtered out). Optionally, `query_openai` matches names to emails.

``` python
import re, requests, io, PyPDF2

def get_emails(pdf_url):
    response = requests.get(pdf_url, stream=True)
    if response.content[:len(b"%PDF-")] != b"%PDF-":
        return []
    reader = PyPDF2.PdfReader(io.BytesIO(response.content))
    text = reader.pages[0].extract_text()
    return re.findall(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+", text)
```

### Snowball Expansion
To expand the base graph, `snowball.py` defines several crawlers:

* `snowball_abstracts`: fetches an author’s publications and parses them with lxml by default.
* `snowball_cheap`: scrapes a lightweight publication list.
* `snowball_expensive`: visits the colleagues page, fetches shared papers, and calls `expand_graph` to update the graph.
* `snowball_generator`: wraps these functions, iterating over authors, handling errors, and logging progress.

The `build_graph.ipynb` notebook shows how to run snowball crawls across all nodes, resuming from checkpoints and saving updated graphs.

``` python
from generate_graph.snowball import snowball_generator

for author_id in list(g.nodes):
    success = snowball_generator(g, author_id)
    if not success:
        break  # handle IP blocks by resuming later
```

### Visualizing the Graph
`experiment.ipynb` demonstrates visualisation with NetworkX + Matplotlib, using a custom graph_vis function (Kamada–Kawai layout).

``` python
import matplotlib.pyplot as plt
import networkx as nx

def graph_vis(graph, image_path):
    pos = nx.kamada_kawai_layout(graph)
    plt.figure(figsize=(15, 10))
    nx.draw(graph, pos, node_size=15, alpha=0.4, width=0.3)
    plt.savefig(image_path)
```
**Initial Plot of CHIWORK '22 and '23**
![plot](./figures/chiwork.png)

**Expanded Abstracts Graph After 1 Snowball Cycle**
![plot](./figures/chiwork_showball_abstract.png)

### Analyzing Author Similarity
Finally, `experiment_heuristic_titles.ipynb` explores author similarity:

* TF-IDF + cosine similarity: vectorises titles with scikit-learn.
* LDA: builds topic distributions (Gensim) and compares with Hellinger distance.
* BERT embeddings: uses Hugging Face models to compute semantic similarity.

These methods suggest how to weight edges or recommend collaborators by topical or semantic closeness.

## Performance Benchmarks

The [stored results](benchmarks/results.json) show an **8.71x speedup for parsing** author publication pages and a **7.03x speedup for parsing and NetworkX graph construction**. Times are medians for the full corpus. Speedups use the unrounded medians.

| Scenario | BeautifulSoup | lxml | Speedup |
| --- | ---: | ---: | ---: |
| Parsing only | 370.18 ms | 42.52 ms | **8.71x** |
| Parsing and graph construction | 393.80 ms | 56.02 ms | **7.03x** |

### Parser changes

The [original parser](src/generate_graph/snowball.py) uses BeautifulSoup with Python’s `html.parser`, searches each listing repeatedly for metadata, checks a list for duplicate authors and generates pairs with nested loops. It remains available through `snowball_abstracts(..., parser="bs4")`.

The [default lxml parser](src/generate_graph/publications.py) uses four optimisations.

* A compiled XPath expression selects publication listings across pages without recompiling the query.
* One traversal of relevant DOM elements locates the title, abstract, access badges and author list for each paper.
* A per-paper set tracks author URL and name pairs, preserving first-seen node order while avoiding linear membership scans.
* `itertools.combinations(urls, 2)` generates co-author pairs directly from the original URL sequence, preserving edge order.

### Method and limitations

The [benchmark](benchmarks/benchmark_scraper.py) reconstructs **669 publication listings across 82 HTML pages** from the base and snowball GML graphs. Each scenario uses three warm-ups and **30 measured iterations** with randomised parser order. The recorded run used Python 3.12.1 on macOS 13.5 (ARM64).

Before timing, the benchmark verifies identical ordered nodes, edges and metadata on every page, complete DOI coverage and equal graphs, including node, edge and neighbour order. Both parsers produced 2,068 nodes and 10,482 edges.

**Offline scope.** The synthetic pages contain only extraction fields and omit site navigation and scripts. The graphs cannot reliably recover full bylines, solo papers, repeated listings or original pagination. These timings exclude network requests, server delays and rate limits, so the speedups do not predict end-to-end crawl time.

### Reproduce the benchmark

From the repository root, install the dependencies and run the benchmark. The script overwrites `benchmarks/results.json`.

```sh
python -m pip install -r requirements.txt
python benchmarks/benchmark_scraper.py --iterations 30
```
