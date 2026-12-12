"""Company discovery from the Common Crawl index, and the retries it leans on."""

from __future__ import annotations

import dataclasses
import json

import httpx
import pytest

from jobfinder import db, discover
from jobfinder.fetch import Fetcher, FetchError, NetworkError, Page, SourceBlocked
from tests.test_collectors import FakeFetcher

CDX = "https://index.example/CC-1-index"


def _fetcher(cfg, statuses: list[int]) -> Fetcher:
    """A real fetcher with no waits, answering with these statuses in turn."""
    cfg = dataclasses.replace(
        cfg, fetch=cfg.fetch | {"retry_wait_s": 0, "api_gap_s": 0, "api_jitter_s": 0}
    )
    fetcher = Fetcher(cfg, run_started=discover.datetime.now().astimezone())
    answers = iter(statuses)
    fetcher._local.client = httpx.Client(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(next(answers), json={"pages": 1})
        )
    )
    return fetcher


def test_a_gateway_timeout_is_tried_again(cfg, conn):
    page = _fetcher(cfg, [504, 502, 200]).get("commoncrawl", CDX, kind="api")
    assert page.status == 200


def test_a_gateway_that_keeps_failing_is_an_error_not_a_block(cfg, conn):
    with pytest.raises(FetchError) as caught:
        _fetcher(cfg, [504, 504, 504]).get("commoncrawl", CDX, kind="api")
    assert not isinstance(caught.value, SourceBlocked)
    with pytest.raises(SourceBlocked):
        _fetcher(cfg, [503, 503, 503]).get("commoncrawl", CDX, kind="api")


class CrawlFetcher(FakeFetcher):
    def close(self) -> None:
        pass


def _lever_line(slug: str) -> str:
    return json.dumps({"url": f"https://jobs.lever.co/{slug}/123"})


def test_a_system_counts_as_read_only_when_its_searches_finished(
    cfg, conn, monkeypatch
):
    lever = {"url": "jobs.lever.co/*", "output": "json", "fl": "url"}
    fake = CrawlFetcher(
        {
            discover.COLLINFO: [{"id": "CC-1", "cdx-api": CDX}],
            str(httpx.URL(CDX, params=lever | {"showNumPages": "true"})): {"pages": 1},
            str(httpx.URL(CDX, params=lever | {"page": 0})): "\n".join(
                [_lever_line("acme"), _lever_line("acme"), _lever_line("globex")]
            ),
            # Greenhouse's searches get no answer: a 404 page, which does not parse
        }
    )
    monkeypatch.setattr(discover, "Fetcher", lambda cfg, run_started: fake)
    monkeypatch.setattr(discover, "check_new_boards", lambda cfg, fetcher, systems: 0)
    wayback = []
    monkeypatch.setattr(
        discover,
        "_wayback_boards",
        lambda conn, fetcher, ats, force: wayback.append(ats) or (0, 0),
    )

    assert discover.discover(cfg, only="lever") == {"found": 2, "new": 2, "checked": 0}
    assert db.get_setting(conn, "crawl_read:lever") == "CC-1"
    discover.discover(cfg, only="greenhouse")
    assert (
        db.get_setting(conn, "crawl_read:greenhouse") is None
    )  # asked again next time

    asked = len(fake.requests)
    discover.discover(cfg, only="lever")
    assert (
        len(fake.requests) == asked + 1
    )  # only the crawl list: Lever was read from this crawl already
    assert wayback == [
        "lever",
        "greenhouse",
        "lever",
    ]  # the Wayback index is asked either way


class StoppingFetcher(CrawlFetcher):
    """Fails on the URLs in `failing` until they are taken out."""

    def __init__(self, responses, failing) -> None:
        super().__init__(responses)
        self.failing = failing

    def get(
        self,
        source_id,
        url,
        *,
        kind="html",
        params=None,
        headers=None,
        timeout_s=None,
        retries=None,
        fresh=False,
    ):
        full = str(httpx.URL(url, params=params)) if params else url
        if full in self.failing:
            self.requests.append(full)
            raise FetchError("HTTP 503 after 2 retries")
        return super().get(source_id, url, kind=kind, params=params, headers=headers)


CRAWL = {"id": "CC-1", "cdx-api": CDX}
LEVER_SEARCH = {"url": "jobs.lever.co/*", "output": "json", "fl": "url"}
LEVER_PLACE = (
    "crawl_page:jobs.lever.co/*"  # the setting that holds the next page to ask for
)


def _crawl_pages(
    cdx: str, lines_by_page: list[str]
) -> tuple[dict[str, object], list[str]]:
    """The index's answers for Lever's search (the page count and each page), and the page URLs."""
    pages = [
        str(httpx.URL(cdx, params=LEVER_SEARCH | {"page": n}))
        for n in range(len(lines_by_page))
    ]
    count = str(httpx.URL(cdx, params=LEVER_SEARCH | {"showNumPages": "true"}))
    return {count: {"pages": len(pages)}} | dict(zip(pages, lines_by_page)), pages


def test_a_common_crawl_search_resumes_at_the_page_it_stopped_on(cfg, conn):
    answers, page = _crawl_pages(
        CDX,
        [
            "\n".join([_lever_line("acme"), _lever_line("acme")]),
            _lever_line("vrchat"),
            "\n".join([_lever_line("vrchat"), _lever_line("globex")]),
        ],
    )
    fetcher = StoppingFetcher(answers, failing={page[1]})

    assert discover._crawl_boards(conn, fetcher, CRAWL, "lever", force=False) == (1, 1)
    assert db.get_setting(conn, LEVER_PLACE) == "CC-1 1"
    assert db.get_setting(conn, "crawl_read:lever") is None  # page 0's board is saved

    fetcher.failing = set()
    assert discover._crawl_boards(conn, fetcher, CRAWL, "lever", force=False) == (2, 2)
    assert fetcher.requests.count(page[0]) == 1  # not asked again
    assert db.get_setting(conn, "crawl_read:lever") == "CC-1"
    assert {
        r["slug"]
        for r in conn.execute("SELECT slug FROM companies WHERE found_via = 'CC-1'")
    } == {"acme", "vrchat", "globex"}

    asked = len(fetcher.requests)
    assert discover._crawl_boards(conn, fetcher, CRAWL, "lever", force=False) == (0, 0)
    assert len(fetcher.requests) == asked  # read once per crawl


def test_a_new_crawl_is_read_from_its_first_page(cfg, conn):
    answers, _ = _crawl_pages(CDX, [_lever_line("acme"), _lever_line("globex")])
    newer_cdx = "https://index.example/CC-2-index"
    newer_answers, newer_page = _crawl_pages(newer_cdx, [_lever_line("initech")])
    fetcher = CrawlFetcher(answers | newer_answers)
    discover._crawl_boards(conn, fetcher, CRAWL, "lever", force=False)
    assert db.get_setting(conn, LEVER_PLACE) == "CC-1 2"

    newer = {"id": "CC-2", "cdx-api": newer_cdx}
    assert discover._crawl_boards(conn, fetcher, newer, "lever", force=False) == (1, 1)
    assert (
        newer_page[0] in fetcher.requests
    )  # the older crawl's place does not carry over
    assert db.get_setting(conn, "crawl_read:lever") == "CC-2"


def test_a_stopped_forced_reread_of_a_crawl_resumes_on_the_next_run(cfg, conn):
    answers, page = _crawl_pages(CDX, [_lever_line("acme"), _lever_line("globex")])
    fetcher = StoppingFetcher(answers, failing=set())
    discover._crawl_boards(conn, fetcher, CRAWL, "lever", force=False)

    fetcher.failing = {page[1]}
    discover._crawl_boards(conn, fetcher, CRAWL, "lever", force=True)  # from page 0
    assert fetcher.requests.count(page[0]) == 2
    assert db.get_setting(conn, LEVER_PLACE) == "CC-1 1"

    fetcher.failing = set()
    assert discover._crawl_boards(conn, fetcher, CRAWL, "lever", force=False) == (1, 0)
    assert fetcher.requests.count(page[0]) == 2  # page 1 only
    assert db.get_setting(conn, "crawl_read:lever") == "CC-1"


def test_a_busy_common_crawl_index_is_waited_out_not_skipped(cfg, conn, monkeypatch):
    answers, page = _crawl_pages(CDX, [_lever_line("acme"), _lever_line("globex")])

    class BusyTwice(CrawlFetcher):
        """Answers 504 to the first two requests for page 1."""

        busy = 2

        def get(self, source_id, url, *, params=None, **kwargs):
            if str(httpx.URL(url, params=params)) == page[1] and self.busy:
                self.busy -= 1
                raise FetchError("HTTP 504 after 0 retries", 504)
            return super().get(source_id, url, params=params, **kwargs)

    waits = []
    monkeypatch.setattr(discover.time, "sleep", waits.append)
    fetcher = BusyTwice(answers)

    assert discover._crawl_boards(conn, fetcher, CRAWL, "lever", force=False) == (2, 2)
    assert waits == [60, 120]
    assert db.get_setting(conn, "crawl_read:lever") == "CC-1"


def _index_fetcher(cfg, page_bodies: list[str]) -> Fetcher:
    """A real fetcher, cache and all, whose index has one page and answers it with these bodies in turn,
    staying on the last one."""
    cfg = dataclasses.replace(
        cfg, fetch=cfg.fetch | {"retry_wait_s": 0, "api_gap_s": 0, "api_jitter_s": 0}
    )
    fetcher = Fetcher(cfg, run_started=discover.datetime.now().astimezone())

    def answer(request: httpx.Request) -> httpx.Response:
        if "showNumPages" in request.url.params:
            return httpx.Response(200, json={"pages": 1})
        body = page_bodies.pop(0) if len(page_bodies) > 1 else page_bodies[0]
        return httpx.Response(200, text=body)

    fetcher._local.client = httpx.Client(transport=httpx.MockTransport(answer))
    return fetcher


def test_a_cut_page_is_asked_for_again_past_the_fetchers_saved_copy(
    cfg, conn, monkeypatch
):
    whole = "\n".join([_lever_line("acme"), _lever_line("globex")])
    fetcher = _index_fetcher(cfg, [whole[:-20], whole])
    waits = []

    def wait(seconds: float) -> None:
        waits.append(seconds)
        assert len(waits) < 5, "the same cut page keeps coming back"

    monkeypatch.setattr(discover.time, "sleep", wait)

    assert discover._crawl_boards(conn, fetcher, CRAWL, "lever", force=False) == (2, 2)
    assert waits == [
        60
    ]  # one wait: the second answer came from the index, not the saved copy


def test_a_page_of_whole_buffers_is_confirmed_past_the_fetchers_saved_copy(cfg, conn):
    cut = _one_buffer(_lever_line("acme"))
    fetcher = _index_fetcher(cfg, [cut, f"{cut}\n{_lever_line('globex')}"])

    discover._crawl_boards(conn, fetcher, CRAWL, "lever", force=False)
    assert "globex" in _tiers(conn)  # the saved copy would have confirmed the cut page


class TurnsFetcher(CrawlFetcher):
    """Answers each URL in `turns` with its bodies in turn, staying on the last one."""

    def __init__(self, responses, turns: dict[str, list[str]]) -> None:
        super().__init__(responses)
        self.turns = turns

    def get(self, source_id, url, *, params=None, **kwargs):
        full = str(httpx.URL(url, params=params)) if params else url
        if full not in self.turns:
            return super().get(source_id, url, params=params, **kwargs)
        self.requests.append(full)
        bodies = self.turns[full]
        return Page(full, 200, bodies.pop(0) if len(bodies) > 1 else bodies[0])


def _one_buffer(first_line: str) -> str:
    """Whole lines that add up to exactly one of the index's buffers, starting with this line."""
    padding = discover.INDEX_BUFFER_BYTES - len(f"{first_line}\n{_lever_line('')}")
    return f"{first_line}\n{_lever_line('x' * padding)}"


def test_a_page_the_index_cut_mid_line_is_asked_for_again(cfg, conn, monkeypatch):
    answers, page = _crawl_pages(CDX, [""])
    whole = "\n".join([_lever_line("acme"), _lever_line("globex")])
    fetcher = TurnsFetcher(answers, {page[0]: [whole[:-20], whole]})
    waits = []
    monkeypatch.setattr(discover.time, "sleep", waits.append)

    assert discover._crawl_boards(conn, fetcher, CRAWL, "lever", force=False) == (2, 2)
    assert waits == [60]  # waited out like a busy answer
    assert fetcher.requests.count(page[0]) == 2


def test_a_page_cut_between_two_lines_is_caught_by_its_size(cfg, conn):
    answers, page = _crawl_pages(CDX, [""])
    cut = _one_buffer(_lever_line("acme"))  # every line whole, but one buffer exactly
    whole = f"{cut}\n{_lever_line('globex')}"
    fetcher = TurnsFetcher(answers, {page[0]: [cut, whole]})

    assert len(cut.encode()) == discover.INDEX_BUFFER_BYTES
    assert discover._crawl_boards(conn, fetcher, CRAWL, "lever", force=False) == (3, 3)
    assert "globex" in _tiers(conn)


def test_a_whole_page_of_exactly_one_buffer_counts_once_it_comes_twice(cfg, conn):
    answers, page = _crawl_pages(CDX, [""])
    fetcher = TurnsFetcher(answers, {page[0]: [_one_buffer(_lever_line("acme"))]})

    assert discover._crawl_boards(conn, fetcher, CRAWL, "lever", force=False) == (2, 2)
    assert fetcher.requests.count(page[0]) == 2
    assert db.get_setting(conn, "crawl_read:lever") == "CC-1"


def test_the_wayback_index_resumes_at_the_page_it_stopped_on(cfg, conn):
    query = {"url": "jobs.lever.co/", "matchType": "prefix"}
    rows = query | {
        "fl": "original",
        "collapse": "urlkey",
        "filter": ["statuscode:200", f"original:{discover.WAYBACK_QUERIES[0][2]}"],
    }
    page = [
        str(httpx.URL(discover.WAYBACK_CDX, params=rows | {"page": n}))
        for n in range(3)
    ]
    fetcher = StoppingFetcher(
        {
            str(
                httpx.URL(discover.WAYBACK_CDX, params=query | {"showNumPages": "true"})
            ): "3",
            page[0]: "https://jobs.lever.co/acme\nhttps://jobs.lever.co/acme/\n",
            page[1]: "https://jobs.lever.co/vrchat?lever-origin=applied\n",
            page[2]: "https://jobs.lever.co/globex\n",
        },
        failing={page[1]},
    )

    assert discover._wayback_boards(conn, fetcher, "lever", force=False) == (
        2,
        1,
    )  # acme twice: one board
    assert (
        db.get_setting(conn, "wayback_page:lever") == "1"
        and db.get_setting(conn, "wayback_read:lever") is None
    )

    fetcher.failing = set()
    assert discover._wayback_boards(conn, fetcher, "lever", force=False) == (2, 2)
    assert fetcher.requests.count(page[0]) == 1  # not asked again
    assert db.get_setting(conn, "wayback_read:lever")
    assert {
        r["slug"]
        for r in conn.execute("SELECT slug FROM companies WHERE found_via = 'wayback'")
    } == {"acme", "vrchat", "globex"}
    assert discover._wayback_boards(conn, fetcher, "lever", force=False) == (
        0,
        0,
    )  # read once


def test_a_stopped_forced_reread_resumes_on_the_next_run(cfg, conn):
    query = {"url": "jobs.lever.co/", "matchType": "prefix"}
    rows = query | {
        "fl": "original",
        "collapse": "urlkey",
        "filter": ["statuscode:200", f"original:{discover.WAYBACK_QUERIES[0][2]}"],
    }
    page = [
        str(httpx.URL(discover.WAYBACK_CDX, params=rows | {"page": n}))
        for n in range(3)
    ]
    fetcher = StoppingFetcher(
        {
            str(
                httpx.URL(discover.WAYBACK_CDX, params=query | {"showNumPages": "true"})
            ): "3",
            page[0]: "https://jobs.lever.co/acme\n",
            page[1]: "https://jobs.lever.co/vrchat\n",
            page[2]: "https://jobs.lever.co/globex\n",
        },
        failing=set(),
    )
    discover._wayback_boards(conn, fetcher, "lever", force=False)
    assert db.get_setting(conn, "wayback_read:lever")

    fetcher.failing = {page[1]}
    discover._wayback_boards(conn, fetcher, "lever", force=True)  # stops at page 1
    assert db.get_setting(conn, "wayback_page:lever") == "1"

    fetcher.failing = set()
    assert discover._wayback_boards(conn, fetcher, "lever", force=False) == (
        2,
        0,
    )  # pages 1 and 2, no new boards
    assert db.get_setting(conn, "wayback_read:lever")


class BusyFetcher(CrawlFetcher):
    """Answers busy (503, a dropped connection, 504, in turn) `busy` times, then with the page."""

    def __init__(self, busy: int) -> None:
        super().__init__({})
        self.busy = busy

    def get(
        self,
        source_id,
        url,
        *,
        kind="html",
        params=None,
        headers=None,
        timeout_s=None,
        retries=None,
        fresh=False,
    ):
        assert retries == 0  # the waiting is done by the caller
        if self.busy:
            self.busy -= 1
            if self.busy % 3 == 2:
                raise SourceBlocked("HTTP 503 after 0 retries", 503)
            if self.busy % 3 == 1:
                raise NetworkError(
                    "network error after 0 retries: RemoteProtocolError()"
                )
            raise FetchError("HTTP 504 after 0 retries", 504)
        return Page(url, 200, "7")


def test_a_busy_wayback_index_doubles_the_wait_up_to_half_an_hour_then_waits_hourly(
    monkeypatch,
):
    waits = []
    monkeypatch.setattr(discover.time, "sleep", waits.append)
    assert discover._wayback_get(BusyFetcher(busy=6), {}) == "7"
    assert waits == [60, 120, 240, 480, 960, 1800]

    waits.clear()
    assert (
        discover._wayback_get(BusyFetcher(busy=9), {}) == "7"
    )  # never gives up on a busy index
    assert waits == [60, 120, 240, 480, 960, 1800, 3600, 3600, 3600]


def test_a_gateway_or_network_failure_from_the_fetcher_is_marked(cfg, conn):
    with pytest.raises(FetchError) as caught:
        _fetcher(cfg, [504]).get("commoncrawl", CDX, kind="api", retries=0)
    assert caught.value.status == 504

    fetcher = _fetcher(cfg, [])
    fetcher._local.client = httpx.Client(
        transport=httpx.MockTransport(
            lambda request: (_ for _ in ()).throw(
                httpx.ReadTimeout("timed out", request=request)
            )
        )
    )
    with pytest.raises(NetworkError):
        fetcher.get("commoncrawl", CDX, kind="api", retries=0)


def test_another_failure_stops_at_once(monkeypatch):
    class Gone(CrawlFetcher):
        def get(self, source_id, url, **kwargs):
            raise FetchError("HTTP 400 for the index", 400)

    waits = []
    monkeypatch.setattr(discover.time, "sleep", waits.append)
    with pytest.raises(FetchError):
        discover._wayback_get(Gone({}), {})
    assert waits == []


def test_a_board_is_known_whatever_the_case_of_its_slug(cfg, conn):
    upper = ("workday", "acme.wd1.myworkdayjobs.com/Search", {"site": "Search"})
    lower = ("workday", "acme.wd1.myworkdayjobs.com/search", {"site": "search"})

    assert discover._insert(conn, [upper, lower], found_via="test") == 1
    assert discover._insert(conn, [lower], found_via="test") == 0
    assert list(_tiers(conn)) == ["acme.wd1.myworkdayjobs.com/Search"]


class CheckFetcher(CrawlFetcher):
    """Answers each board's list call by slug: an exception to raise, or the postings."""

    def __init__(self, answers) -> None:
        super().__init__({})
        self.answers = answers
        self.asked: list[str] = []

    def get(self, source_id, url, **kwargs):
        slug = httpx.URL(url).path.rstrip("/").rsplit("/", 1)[-1]
        self.asked.append(slug)
        answer = self.answers[slug]
        if isinstance(answer, Exception):
            raise answer
        return Page(url, 200, json.dumps(answer))


def _new_lever_boards(conn, *slugs):
    for slug in slugs:
        conn.execute(
            "INSERT INTO companies (ats, slug, found_via) VALUES ('lever', ?, 'test')",
            (slug,),
        )
    conn.commit()


def _tiers(conn):
    return {
        r["slug"]: r["tier"] for r in conn.execute("SELECT slug, tier FROM companies")
    }


def test_a_broken_board_check_skips_only_that_board(cfg, conn):
    _new_lever_boards(conn, "acme", "globex")
    job = {
        "id": "1",
        "text": "Engineer",
        "hostedUrl": "https://jobs.lever.co/globex/1",
        "categories": {},
    }
    fetcher = CheckFetcher({"acme": FetchError("HTTP 500", 500), "globex": [job]})

    assert discover.check_new_boards(cfg, fetcher, ("lever",)) == 1
    assert _tiers(conn) == {
        "acme": "new",
        "globex": "active",
    }  # acme is asked again next time


@pytest.mark.parametrize("status", [401, 422])
def test_a_board_that_is_not_public_is_dead(cfg, conn, status):
    _new_lever_boards(conn, "acme", "globex")
    fetcher = CheckFetcher({"acme": FetchError(f"HTTP {status}", status), "globex": []})

    assert discover.check_new_boards(cfg, fetcher, ("lever",)) == 2
    assert _tiers(conn) == {"acme": "dead", "globex": "cold"}


def test_the_fetcher_names_the_status_a_board_check_goes_by(cfg, conn):
    cfg = dataclasses.replace(
        cfg, fetch=cfg.fetch | {"api_gap_s": 0, "api_jitter_s": 0}
    )
    fetcher = Fetcher(cfg, run_started=discover.datetime.now().astimezone())
    refuse = httpx.MockTransport(lambda request: httpx.Response(422))
    fetcher._local.client = httpx.Client(transport=refuse)

    with pytest.raises(FetchError) as refused:
        fetcher.get("lever", "https://api.lever.co/v0/postings/acme", kind="api")
    assert refused.value.status == 422


def test_pushback_ends_the_checks_on_a_shared_host(cfg, conn):
    _new_lever_boards(conn, "acme", "globex")
    fetcher = CheckFetcher({"acme": SourceBlocked("HTTP 429", 429), "globex": []})

    assert discover.check_new_boards(cfg, fetcher, ("lever",)) == 0
    assert fetcher.asked == ["acme"]
