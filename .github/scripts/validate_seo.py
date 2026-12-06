"""Check the exact static artifact that will be uploaded to GitHub Pages."""

import csv
import json
import re
import sys
import xml.etree.ElementTree as ET
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit
from urllib.robotparser import RobotFileParser

SITE = "https://innerfirez.github.io/"
HOST = urlsplit(SITE).hostname
NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
LOOPBACK = re.compile(
    r"^(?:https?:)?//(?:localhost\.?|127(?:\.\d{1,3}){3}|0\.0\.0\.0|\[::1\])(?=[:/?#\s]|$)",
    re.IGNORECASE,
)
SOCIAL_URLS = {"og:url", "og:image", "og:image:url", "og:image:secure_url",
               "twitter:url", "twitter:image", "twitter:image:src"}
SCHEMA_URLS = {"@context", "@id", "url", "image", "logo", "mainEntityOfPage", "item",
               "contentUrl", "thumbnailUrl", "sameAs"}


def schema_urls(value, key=None):
    if isinstance(value, dict):
        for field, child in value.items():
            yield from schema_urls(child, field)
    elif isinstance(value, list):
        for child in value:
            yield from schema_urls(child, key)
    elif isinstance(value, str) and key in SCHEMA_URLS:
        yield value


def rss_urls(root):
    for group in root.findall("./channel") + root.findall("./channel/item"):
        for element in group:
            name = element.tag.rsplit("}", 1)[-1]
            if name == "link" or (name == "guid" and element.get("isPermaLink") != "false"):
                yield element.get("href") or element.text or ""
            if name == "enclosure":
                yield element.get("url", "")


def has_loopback(urls):
    return any(LOOPBACK.match(url.strip()) for url in urls)


class Page(HTMLParser):
    def __init__(self, source):
        super().__init__()
        self.canonicals = []
        self.directives = set()
        self.anchors = set()
        self.references = set()
        self.metadata_urls = set()
        self.redirects = False
        self.schema_source = None
        self.feed(source)
        self.close()

    def handle_starttag(self, tag, attrs):
        attrs = {key: value or "" for key, value in attrs}
        if attrs.get("id"):
            self.anchors.add(attrs["id"])
        if tag == "a" and attrs.get("name"):
            self.anchors.add(attrs["name"])
        if tag == "link" and "canonical" in attrs.get("rel", "").lower().split():
            self.canonicals.append(attrs.get("href", ""))
        if tag == "meta":
            name = attrs.get("name", "").lower()
            content = attrs.get("content", "")
            if name == "robots" or "bot" in name:
                self.directives.update(re.split(r"[,\s]+", content.lower()))
            if name in SOCIAL_URLS or attrs.get("property", "").lower() in SOCIAL_URLS:
                self.metadata_urls.add(content)
                self.references.add(content)
            if attrs.get("http-equiv", "").lower() == "refresh":
                self.redirects = True
                target = re.search(r"\burl\s*=\s*(.+)", content, re.IGNORECASE)
                if target:
                    self.metadata_urls.add(target[1].strip(" \'\""))
        if tag == "script" and attrs.get("type", "").lower() == "application/ld+json":
            self.schema_source = []
        for attribute in ("href", "src", "poster"):
            if attrs.get(attribute):
                self.references.add(attrs[attribute])
                # Article links can point to loopback as part of a demonstration.
                if tag != "a":
                    self.metadata_urls.add(attrs[attribute])

    def handle_data(self, data):
        if self.schema_source is not None:
            self.schema_source.append(data)

    def handle_endtag(self, tag):
        if tag == "script" and self.schema_source is not None:
            schema = json.loads("".join(self.schema_source))
            self.metadata_urls.update(schema_urls(schema))
            self.schema_source = None


def output_path(url):
    path = unquote(urlsplit(url).path).lstrip("/")
    if not path or path.endswith("/"):
        return path + "index.html"
    return path


def validate(output, inventory):
    errors = set()
    pages = {}
    files = set()
    for file in output.rglob("*"):
        if not file.is_file():
            continue
        path = file.relative_to(output).as_posix()
        files.add(path)
        try:
            if file.suffix == ".html":
                page = Page(file.read_text(encoding="utf-8"))
                pages[path] = page
                if has_loopback(page.metadata_urls):
                    errors.add(f"{path}: contains a loopback URL in metadata or resources")
            if file.suffix == ".xml" and path != "sitemap.xml":
                if has_loopback(rss_urls(ET.parse(file).getroot())):
                    errors.add(f"{path}: contains a loopback URL in RSS metadata")
        except (ValueError, ET.ParseError) as error:
            errors.add(f"{path}: {error}")

    sitemap = ET.parse(output / "sitemap.xml").getroot()
    if sitemap.tag != NS + "urlset" or not len(sitemap):
        errors.add("sitemap.xml: expected a nonempty sitemap urlset")
    urls = set()
    for entry in sitemap:
        locations = entry.findall(NS + "loc")
        if entry.tag != NS + "url" or len(locations) != 1 or not locations[0].text:
            errors.add("sitemap.xml: expected one nonempty loc per url")
            continue
        url = locations[0].text
        parts = urlsplit(url)
        if not url.startswith(SITE) or parts.query or parts.fragment or any(c.isspace() for c in url):
            errors.add(f"sitemap.xml: invalid production URL {url!r}")
            continue
        if url in urls:
            errors.add(f"sitemap.xml: duplicate URL {url}")
        urls.add(url)
        for lastmod in entry.findall(NS + "lastmod"):
            datetime.fromisoformat(lastmod.text or "")

    robots = RobotFileParser()
    robots.parse((output / "robots.txt").read_text(encoding="utf-8").splitlines())
    if robots.site_maps() != [SITE + "sitemap.xml"]:
        errors.add("robots.txt: expected the production sitemap URL")

    with inventory.open(encoding="utf-8", newline="") as file:
        posts = {
            row["permalink"]
            for row in csv.DictReader(file)
            if row["kind"] == "page" and row["section"] == "posts"
        }
    if not posts:
        errors.add("Hugo published inventory has no articles")
    for url in posts - urls:
        errors.add(f"sitemap.xml: published article missing: {url}")
    for url in {SITE, SITE + "posts/"} - urls:
        errors.add(f"sitemap.xml: required index page missing: {url}")

    for url in urls:
        page = pages.get(output_path(url))
        if page is None:
            errors.add(f"sitemap.xml: no generated HTML for {url}")
            continue
        if page.redirects:
            errors.add(f"{url}: sitemap URL has an HTML redirect")
        if page.canonicals != [url]:
            errors.add(f"{url}: expected one self-referencing canonical, got {page.canonicals}")
        if page.directives & {"noindex", "nofollow", "none"}:
            errors.add(f"{url}: has a restrictive robots meta directive")
        if not all(robots.can_fetch(bot, url) for bot in ("*", "Googlebot")):
            errors.add(f"robots.txt: blocks crawling {url}")

    # Check local targets and fragments without making network requests during CI.
    for path, page in pages.items():
        current_url = SITE + path
        if path == "index.html" or path.endswith("/index.html"):
            current_url = current_url.removesuffix("index.html")
        for reference in page.references:
            target = urlsplit(urljoin(current_url, reference))
            if target.hostname != HOST:
                continue
            if target.scheme != "https" or target.netloc != HOST:
                errors.add(f"{path}: noncanonical site origin in {reference!r}")
                continue
            target_path = output_path(target.geturl())
            if target_path not in files and target_path + "/index.html" in files:
                target_path += "/index.html"
            if target_path not in files:
                errors.add(f"{path}: missing internal target {reference!r}")
            elif target.fragment and target_path in pages:
                anchor = unquote(target.fragment.split(":~:", 1)[0])
                if anchor and anchor.lower() != "top" and anchor not in pages[target_path].anchors:
                    errors.add(f"{path}: missing internal fragment {reference!r}")

    return errors, len(posts), len(urls)


if __name__ == "__main__":
    try:
        problems, posts, urls = validate(Path(sys.argv[1]), Path(sys.argv[2]))
    except (OSError, ValueError, ET.ParseError, KeyError) as error:
        sys.exit(f"SEO validation failed: {error}")
    if problems:
        sys.exit("SEO validation failed:\n" + "\n".join(sorted(problems)))
    print(f"SEO validation passed: {posts} published articles and {urls} sitemap URLs")
