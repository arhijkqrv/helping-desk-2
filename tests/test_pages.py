"""How the pages travel and what every page has: compression, one dictionary per page, the icon of
the site, its name, headings without gaps, the robots file (stage 2 of the audit plan)."""

import html
import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

PUBLIC = Path(__file__).resolve().parent.parent / "public"
PAGES = sorted(PUBLIC.glob("*.html"))


def dictionaries(html: str) -> list[str]:
    return re.findall(r'<script src="/lang/(\w+)\.js"', html)


# ------------------------------------------------------------ what travels
def test_answers_are_compressed(client):
    with client.stream("GET", "/styles.css", headers={"Accept-Encoding": "gzip"}) as styles:
        sent = b"".join(styles.iter_raw())
        assert styles.headers["content-encoding"] == "gzip"
    assert len(sent) < len((PUBLIC / "styles.css").read_bytes()) / 3           # sent much smaller


def test_a_page_gets_only_the_dictionary_of_its_language(client):
    assert dictionaries(client.get("/").text) == ["ru", "kk"]                  # first visit: no choice yet
    client.cookies.set("lang", "ru")
    page = client.get("/track.html").text
    assert dictionaries(page) == ["ru"] and '<html lang="ru">' in page
    client.cookies.set("lang", "en")
    assert dictionaries(client.get("/faq.html").text) == []                      # English needs none
    kazakh = client.get("/faq.html?lang=kk").text                                  # a link with ?lang= wins
    assert dictionaries(kazakh) == ["kk"] and '<html lang="kk">' in kazakh
    client.cookies.set("lang", "xx")
    assert dictionaries(client.get("/").text) == ["ru", "kk"]                  # an unknown value is ignored


def test_a_page_is_never_taken_from_the_cache_in_another_language(client):
    """The same file looks different in each language: no "not modified" for pages."""
    first = client.get("/faq.html")
    assert "etag" not in first.headers and "Cookie" in first.headers["vary"]
    again = client.get("/faq.html", headers={"If-None-Match": '"anything"', "If-Modified-Since": "Wed, 01 Jan 2031 00:00:00 GMT"})
    assert again.status_code == 200
    assert client.get("/styles.css").headers.get("etag")                          # other files keep their cache


def test_the_missing_page_is_translated_too(client):
    client.cookies.set("lang", "kk")
    missing = client.get("/no-such-page.html")
    assert missing.status_code == 404 and dictionaries(missing.text) == ["kk"]


# ------------------------------------------------------------ every page
def test_the_icon_of_the_site(client):
    icon = client.get("/favicon.ico")
    assert icon.status_code == 200 and icon.headers["content-type"].startswith("image/svg+xml")
    for page in PAGES:
        assert '<link rel="icon" href="/favicon.svg" type="image/svg+xml" />' in page.read_text(encoding="utf-8"), page.name


def test_the_name_of_the_site_is_written_one_way():
    for page in PAGES:
        assert "Helping desk" not in page.read_text(encoding="utf-8"), page.name


class Headings(HTMLParser):
    def __init__(self):
        super().__init__()
        self.levels = []

    def handle_starttag(self, tag, attrs):
        if re.fullmatch(r"h[1-6]", tag):
            self.levels.append(int(tag[1]))


@pytest.mark.parametrize("page", PAGES, ids=lambda page: page.name)
def test_headings_go_down_one_level_at_a_time(page):
    """A screen reader lists the headings of a page: h1 straight to h3 looks like a missing part."""
    parser = Headings()
    parser.feed(page.read_text(encoding="utf-8"))
    for before, after in zip([0] + parser.levels, parser.levels):
        assert after <= before + 1, f"{page.name}: h{before} then h{after}"


def test_scripts_draw_no_headings_below_h2():
    """Panels drawn by the scripts sit right under the h1 of their page."""
    for script in PUBLIC.glob("*.js"):
        assert not re.search(r'h\("h[3-6]"', script.read_text(encoding="utf-8")), script.name


def test_the_skip_link_target_is_unique():
    """"Skip to content" gives <main> the id "main": no page may use it for anything else, or a
    script that fills its own element by id would fill the whole page instead."""
    for page in PAGES:
        assert 'id="main"' not in page.read_text(encoding="utf-8"), page.name
    assert 'main.id = main.id || "main"' in (PUBLIC / "common.js").read_text(encoding="utf-8")


def test_search_engines(client):
    robots = client.get("/robots.txt")
    assert robots.status_code == 200 and "Disallow: /dashboard.html" in robots.text
    for name in ("index.html", "faq.html"):
        assert '<meta name="description"' in (PUBLIC / name).read_text(encoding="utf-8"), name


# The scripts of a page share one set of names: a second "const DRAFT_KEY" stops the whole
# second script, and the page stays empty (defect D-09, the FAQ editor).
TOP_LEVEL_NAME = re.compile(r"^(?:async\s+)?(?:function\s+([A-Za-z_$][\w$]*)|(?:const|let|var|class)\s+([A-Za-z_$][\w$]*))",
                            re.MULTILINE)


def test_d09_the_scripts_of_a_page_never_declare_the_same_name_twice():
    clashes = []
    for page in sorted(PUBLIC.glob("*.html")):
        declared: dict[str, str] = {}
        for script in re.findall(r'<script src="/([^"]+)"', page.read_text(encoding="utf-8")):
            for function, variable in TOP_LEVEL_NAME.findall((PUBLIC / script).read_text(encoding="utf-8")):
                name = function or variable
                if name in declared:
                    clashes.append(f"{page.name}: {name} in {declared[name]} and {script}")
                declared.setdefault(name, script)
    assert clashes == []


# A place of the site is linked once on a page: the top bar of a guest has "For staff" and the
# language; a signed-in student has New request ("/"), My requests, FAQ and the account in the
# menu on the left (public/common.js). A second link to the same place under a card or as a button
# is one too many (defect D-10).
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
STUDENT_MENU = {"/", "/my-requests.html", "/faq.html", "/student-account.html"}
GUEST_BAR = {"/department-login.html"}


class Links(HTMLParser):
    """Every link of a page: its address, the ids of the elements around it, and whether it is a
    button or sits in the row of links at the bottom of a card."""

    def __init__(self):
        super().__init__()
        self.open, self.links = [], []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = set((attrs.get("class") or "").split())
        if tag == "a":
            bottom = "btn" in classes or any({"card-footer", "footer-links"} & around for _, around, _ in self.open)
            self.links.append((attrs.get("href"), {name for _, _, name in self.open if name}, bottom))
        if tag not in VOID:
            self.open.append((tag, classes, attrs.get("id")))

    def handle_endtag(self, tag):
        # "<input ... />" ends an element that was never opened: only close what is open
        if any(name == tag for name, _, _ in self.open):
            while self.open.pop()[0] != tag:
                pass


def links(name: str) -> list[tuple]:
    parser = Links()
    parser.feed((PUBLIC / name).read_text(encoding="utf-8"))
    return parser.links


def test_d10_a_page_does_not_repeat_the_menu():
    home = links("index.html")
    guest = [href for href, around, _ in home if "guestHome" in around]
    assert not GUEST_BAR & set(guest)                     # "For staff" is in the top bar
    assert guest.count("/faq.html") == 1                  # under the frequent questions, the only way to the FAQ
    student = {href for href, around, _ in home if "homeGrid" in around}
    assert not STUDENT_MENU & student                     # the form card had FAQ and My requests at its bottom
    login = [href for href, _, _ in links("student-login.html")]
    assert not GUEST_BAR & set(login) and login.count("/faq.html") == 1
    for name in ("my-requests.html", "student-account.html", "submitted.html", "track.html"):
        bottom = {href for href, _, at_bottom in links(name) if at_bottom}
        assert not STUDENT_MENU & bottom, name


def test_the_example_on_the_home_page_is_what_the_ai_really_does(client):
    """"How it works" follows one request: the department and the deadline it shows are what the
    AI gives that text, in every language of the site (HOME_EXAMPLE in public/app.js)."""
    from app.ai import pipeline
    from tests.test_i18n import dictionary

    page = (PUBLIC / "index.html").read_text(encoding="utf-8")
    english = html.unescape(re.search(r'<p id="exampleText" class="how-quote">([^<]+)</p>', page).group(1))
    shown = re.search(r'HOME_EXAMPLE = \{ department: "(\w+)", priority: "(\w+)" \}',
                      (PUBLIC / "app.js").read_text(encoding="utf-8")).groups()
    for text in (english, dictionary("ru")["texts"][english], dictionary("kk")["texts"][english]):
        result = pipeline.triage(text)
        assert (result.department, result.priority, result.needs_review) == (*shown, False), text
