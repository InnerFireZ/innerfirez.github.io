import tempfile
import unittest
from xml.etree.ElementTree import ParseError
from pathlib import Path

from validate_seo import NS, SITE, validate


class ValidationTests(unittest.TestCase):
    POST = SITE + "posts/example/"
    ARTICLE = "posts/example/index.html"

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.inventory = self.root / "published.csv"
        self.inventory.write_text(f"kind,section,permalink\npage,posts,{self.POST}\n")
        self.output = self.root / "site"
        self.write("index.html", self.page(SITE, '<a href="/posts/">Archive</a>'))
        self.write("posts/index.html", self.page(SITE + "posts/", f'<a href="{self.POST}">Article</a>'))
        self.write(self.ARTICLE, self.page(self.POST))
        self.robots = f"User-agent: *\nAllow: /\nSitemap: {SITE}sitemap.xml\n"
        self.write("robots.txt", self.robots)
        self.sitemap = self.make_sitemap(SITE, SITE + "posts/", self.POST)
        self.write("sitemap.xml", self.sitemap)

    @staticmethod
    def make_sitemap(*urls):
        entries = "".join(f"<url><loc>{url}</loc></url>" for url in urls)
        return f'<urlset xmlns="{NS[1:-1]}">{entries}</urlset>'

    @staticmethod
    def page(url, body="", head=""):
        return f'<head><link rel="canonical" href="{url}">{head}</head><body>{body}</body>'

    def write(self, name, contents):
        path = self.output / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents, encoding="utf-8")

    def errors(self):
        return "\n".join(sorted(validate(self.output, self.inventory)[0]))

    def test_examples_are_allowed(self):
        self.write(self.ARTICLE, self.page(
            self.POST,
            '<article><pre><code>http://localhost:1313/</code></pre>'
            '<a href="http://127.0.0.1:8080/">Loopback example</a></article>',
            '<meta name="description" content="An example at http://localhost:1313/">'
            '<script type="application/ld+json">'
            '{"@type":"BlogPosting","articleBody":"Example at http://localhost:1313/"}'
            '</script>',
        ))
        self.write("index.xml",
                   "<rss><channel><item><description>http://localhost:1313/</description>"
                   f"<link>{self.POST}</link></item></channel></rss>")
        self.assertEqual(self.errors(), "")

    def test_article_failures(self):
        for head, body, expected in (
            ('<meta property="og:url" content="//localhost/">', "", "loopback URL"),
            ('<script type="application/ld+json">{"@id":"http://127.0.0.1/"}</script>',
             "", "loopback URL"),
            ('<meta name="googlebot" content="noindex">', "", "restrictive robots"),
            ('<meta http-equiv="refresh" content="0; url=/">', "", "HTML redirect"),
            ("", '<a href="/posts/missing/">Missing</a>', "missing internal target"),
        ):
            with self.subTest(expected=expected):
                self.write(self.ARTICLE, self.page(self.POST, body, head))
                self.assertIn(expected, self.errors())

        self.write(self.ARTICLE, self.page(SITE))
        self.assertIn("self-referencing canonical", self.errors())

    def test_sitemap_and_robots_failures(self):
        for name in ("sitemap.xml", "robots.txt"):
            with self.subTest(name=name):
                path = self.output / name
                original = path.read_text()
                path.unlink()
                with self.assertRaises(FileNotFoundError):
                    self.errors()
                self.write(name, original)

        self.write("sitemap.xml", self.make_sitemap(SITE, SITE + "posts/"))
        self.assertIn("published article missing", self.errors())
        self.write("sitemap.xml", self.make_sitemap(SITE, SITE + "posts/", self.POST, self.POST))
        self.assertIn("duplicate URL", self.errors())
        self.write("sitemap.xml", "<urlset>")
        with self.assertRaises(ParseError):
            self.errors()

        self.write("sitemap.xml", self.sitemap)
        self.write("robots.txt", self.robots.replace(SITE, "http://localhost/"))
        self.assertIn("expected the production sitemap URL", self.errors())
        self.write("robots.txt", self.robots.replace("Allow: /", "Disallow: /posts/"))
        self.assertIn("blocks crawling", self.errors())

    def test_rss_loopback_is_rejected(self):
        self.write("index.xml", "<rss><channel><item><link>http://localhost:1313/</link>"
                                "</item></channel></rss>")
        self.assertIn("loopback URL in RSS metadata", self.errors())
