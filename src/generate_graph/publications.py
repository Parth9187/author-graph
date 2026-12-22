"""Offline parsing of ACM author publication listings."""

from itertools import combinations

from lxml import etree, html


_ACCESS = {
    "This content is available through an open access license": 1,
    "This content is available through a public access license": 2,
    "This content is available for free": 3,
}
# Later matches in the BeautifulSoup implementation override earlier ones.
_ACCESS_NAMES = ("CLOSED", "OPEN", "PUBLIC", "FREE")
_PAPERS = etree.XPath(
    "//li[normalize-space(@class)='search__item issue-item-container']"
)


def _paper_details(paper):
    title = abstract = authors = None
    access = 0
    for element in paper.iterdescendants("h5", "ul", "div"):
        if element.tag == "div":
            access = max(access, _ACCESS.get(element.get("title"), 0))
            if abstract is None and "issue-item__abstract" in element.get("class", "").split():
                abstract = element
        elif element.tag == "h5":
            if title is None and "issue-item__title" in element.get("class", "").split():
                title = element
        elif authors is None and element.get("title") == "list of authors":
            authors = element

    href = title.find(".//*[@href]").get("href")
    doi = "/".join(href.rsplit("/", 2)[-2:])
    paragraph = abstract.find(".//p") if abstract is not None else None
    info = [
        doi,
        title.text_content(),
        "https://doi.org/" + doi,
        "NoURL",
        paragraph.text_content() if paragraph is not None else "NoAbstract",
        _ACCESS_NAMES[access],
    ]
    return info, authors


def parse_publications(source, url_addon="https://dl.acm.org"):
    """Return ordered nodes and edges for an author publications page."""
    nodes = []
    edges = []
    try:
        document = html.fromstring(source)
    except etree.ParserError:  # Empty or comment-only response
        return nodes, edges

    for paper in _PAPERS(document):
        info, authors = _paper_details(paper)
        # Only nodes are deduplicated, and only within a single paper.
        seen = set()
        urls = []
        for link in authors.iterdescendants("a"):
            url = url_addon + link.attrib["href"]
            name = link.find(".//span").text_content()
            urls.append(url)
            key = (url, name)
            if key not in seen:
                seen.add(key)
                nodes.append([url, name])

        edges.extend([pair, info] for pair in combinations(urls, 2))
    return nodes, edges
