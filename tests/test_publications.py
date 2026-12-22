import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from generate_graph.snowball import parse_publications, parse_publications_bs4, snowball_abstracts


def listing(authors="abc", licenses=(), abstract=True):
    links = "".join(
        f'<li><a href="/{key}"><span>Dr. <b>{key.upper()}</b></span></a></li>'
        for key in authors
    )
    badges = "".join(
        f'<div title="This content is available {license}"></div>'
        for license in licenses
    )
    summary = (
        '<div class="issue-item__abstract"><p>Résumé &amp; <i>data</i></p><p>More</p></div>'
        if abstract else ""
    )
    return f"""
        <li class="search__item issue-item-container">
          <h5 class="extra issue-item__title"><a href="/doi/abs/10.1/42">A <em>study</em></a></h5>
          <ul title="list of authors">{links}</ul>
          {badges}{summary}
        </li>"""


class PublicationTests(unittest.TestCase):
    def compare(self, source):
        result = parse_publications(source, "https://example.org")
        self.assertEqual(result, parse_publications_bs4(source, "https://example.org"))
        return result

    def test_access_and_metadata(self):
        opened = "through an open access license"
        public = "through a public access license"
        free = "for free"
        for licenses, status in [
            ((), "CLOSED"), ((opened,), "OPEN"), ((public,), "PUBLIC"),
            ((free,), "FREE"), ((free, public, opened), "FREE"),
        ]:
            with self.subTest(status=status):
                nodes, edges = self.compare(listing(licenses=licenses))
                self.assertEqual(len(nodes), 3)
                self.assertEqual(len(edges), 3)
                self.assertEqual(edges[0][1], [
                    "10.1/42", "A study", "https://doi.org/10.1/42",
                    "NoURL", "Résumé & data", status,
                ])

    def test_duplicate_and_single_authors_across_papers(self):
        nodes, edges = self.compare(
            "<ul>" + listing("aba", abstract=False) + listing("a") + "</ul>"
        )
        self.assertEqual(len(nodes), 3)
        self.assertEqual(len(edges), 3)
        self.assertEqual(edges[0][1][4], "NoAbstract")

    def test_no_results(self):
        for source in ("", "<!-- empty -->", "<ul><li>Other</li></ul>"):
            self.assertEqual(self.compare(source), ([], []))

    @patch("generate_graph.snowball.requests.get")
    def test_workflow(self, get):
        get.return_value.text = listing()
        with patch("generate_graph.snowball.parse_publications", wraps=parse_publications) as fast:
            result = snowball_abstracts("profile", "base")
            fast.assert_called_once_with(get.return_value.text, "base")
        get.assert_called_once_with("profile/publications")
        self.assertEqual(result, snowball_abstracts("profile", "base", parser="bs4"))
        self.assertEqual(result[0][0], ["base/a", "Dr. A"])
