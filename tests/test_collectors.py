"""Parser tests against small hand-made responses shaped like each API's real ones."""

from __future__ import annotations

import json
import re
import time
from typing import Any

import pytest
from httpx import URL

from jobfinder.collectors import (
    BoardGone,
    Context,
    Summary,
    ashby,
    greenhouse,
    hn,
    json_apis,
    lever,
    pages,
    rss,
    workday,
)
from jobfinder.collectors.runner import detail_loader
from jobfinder.discover import board_from_url
from jobfinder.fetch import Page


class FakeFetcher:
    """Answers by URL (with query) from a dict; records every request."""

    def __init__(self, responses: dict[str, Any]) -> None:
        self.responses = responses
        self.requests: list[str] = []
        self.bodies: list[Any] = []

    def _answer(self, url: str) -> Page:
        self.requests.append(url)
        body = self.responses.get(url)
        if body is None:
            return Page(url, 404, "")
        return Page(url, 200, body if isinstance(body, str) else json.dumps(body))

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
        return self._answer(str(URL(url, params=params)) if params else url)

    def post_json(self, source_id, url, body, *, kind="api"):
        self.bodies.append(body)
        paging = "&".join(
            f"{key}={body[key]}" for key in ("offset", "page") if key in body
        )
        return self._answer(f"{url}#{paging}")


def ctx_for(
    fetcher: FakeFetcher,
    config: dict | None = None,
    board: dict | None = None,
    known=(),
) -> Context:
    return Context(
        source_id="test",
        config=config or {},
        fetcher=fetcher,  # type: ignore[arg-type]
        known=lambda ids: set(ids) & set(known),
        deadline=time.time() + 60,
        board=board,
    )


def test_greenhouse_list_and_detail():
    base = "https://boards-api.greenhouse.io/v1/boards/acme/jobs"
    fetcher = FakeFetcher(
        {
            base: {
                "jobs": [
                    {
                        "id": 7,
                        "absolute_url": "https://boards.greenhouse.io/acme/jobs/7",
                        "title": "Backend Engineer",
                        "company_name": "Acme",
                        "location": {"name": "Tokyo"},
                        "first_published": "2026-10-01T00:00:00Z",
                    }
                ]
            },
            f"{base}/7": {
                "content": "&lt;h2&gt;Requirements&lt;/h2&gt;&lt;p&gt;Go&lt;/p&gt;"
            },
        }
    )
    ctx = ctx_for(fetcher, board={"slug": "acme"})
    listing = greenhouse.list_postings(ctx, None)
    assert listing.seen_ids == {"7"}
    summary = listing.summaries[0]
    assert (summary.title, summary.company, summary.location) == (
        "Backend Engineer",
        "Acme",
        "Tokyo",
    )
    assert (
        greenhouse.fetch_detail(ctx, summary).description
        == "<h2>Requirements</h2><p>Go</p>"
    )


def test_greenhouse_dead_board():
    with pytest.raises(BoardGone):
        greenhouse.list_postings(ctx_for(FakeFetcher({}), board={"slug": "gone"}), None)


def test_lever_salary_and_remote():
    fetcher = FakeFetcher(
        {
            "https://api.lever.co/v0/postings/acme?mode=json": [
                {
                    "id": "abc",
                    "text": "Frontend Engineer",
                    "hostedUrl": "https://jobs.lever.co/acme/abc",
                    "createdAt": 1_790_000_000_000,
                    "workplaceType": "remote",
                    "categories": {"location": "Tokyo", "commitment": "Full-time"},
                    "description": "<p>Intro</p>",
                    "lists": [{"text": "Requirements", "content": "<li>React</li>"}],
                    "salaryRange": {
                        "min": 8_000_000,
                        "max": 10_000_000,
                        "currency": "JPY",
                        "interval": "per-year-salary",
                    },
                }
            ],
        }
    )
    summary = lever.list_postings(
        ctx_for(fetcher, board={"slug": "acme"}), None
    ).summaries[0]
    assert summary.location == "Tokyo; Remote"
    assert (
        summary.fields["pay_currency"] == "JPY"
        and summary.fields["pay_period"] == "year"
    )
    assert summary.fields["employment_type"] == "Full-time"
    assert "<h3>Requirements</h3><ul><li>React</li></ul>" in summary.description


def test_ashby_compensation_tiers():
    fetcher = FakeFetcher(
        {
            "https://api.ashbyhq.com/posting-api/job-board/acme?includeCompensation=true": {
                "jobs": [
                    {
                        "id": "j1",
                        "title": "Engineer",
                        "location": "Osaka",
                        "isRemote": False,
                        "employmentType": "FullTime",
                        "jobUrl": "https://jobs.ashbyhq.com/acme/j1",
                        "descriptionHtml": "<p>x</p>",
                        "isListed": True,
                        "compensation": {
                            "compensationTiers": [
                                {
                                    "components": [
                                        {
                                            "compensationType": "EquityPercentage",
                                            "minValue": 0.1,
                                        },
                                        {
                                            "compensationType": "Salary",
                                            "interval": "1 YEAR",
                                            "currencyCode": "USD",
                                            "minValue": 90000,
                                            "maxValue": 120000,
                                        },
                                    ]
                                }
                            ]
                        },
                    },
                    {"id": "j2", "title": "Hidden", "isListed": False, "jobUrl": "x"},
                ]
            },
        }
    )
    listing = ashby.list_postings(ctx_for(fetcher, board={"slug": "acme"}), None)
    assert [s.external_id for s in listing.summaries] == ["j1"]
    assert listing.summaries[0].fields["pay_max"] == 120000


def test_workday_reads_total_from_first_page_only():
    base = "https://acme.wd1.myworkdayjobs.com/wday/cxs/acme/External/jobs"
    posting = lambda n: {
        "title": f"Job {n}",
        "externalPath": f"/job/Tokyo/Job-{n}_R{n}",
        "locationsText": "Tokyo",
        "postedOn": "Posted 3 Days Ago",
    }
    fetcher = FakeFetcher(
        {
            f"{base}#offset=0": {
                "total": 25,
                "jobPostings": [posting(i) for i in range(20)],
            },
            f"{base}#offset=20": {
                "total": 0,
                "jobPostings": [posting(i) for i in range(20, 25)],
            },
        }
    )
    config = {
        "host": "acme.wd1.myworkdayjobs.com",
        "tenant": "acme",
        "site": "External",
    }
    listing = workday.list_postings(
        ctx_for(fetcher, config=config, board={"slug": "acme"}), None
    )
    assert len(listing.summaries) == 25
    assert (
        listing.summaries[0].url
        == "https://acme.wd1.myworkdayjobs.com/External/job/Tokyo/Job-0_R0"
    )
    assert listing.summaries[0].posted_at is not None


def test_job_links_from_cards_and_sitemaps():
    pattern = re.compile(r"^https://example\.com/jobs/(\d+)")
    html = '<a href="/jobs/1"><img></a><a href="/jobs/1">Backend Engineer</a><div data-href="/jobs/2">Card</div>'
    links = list(pages.job_links(html, "https://example.com/list", pattern))
    assert [i for i, _ in links] == ["1", "1", "2"]
    sitemap = '<?xml version="1.0"?><urlset><url><loc>https://example.com/jobs/9</loc></url></urlset>'
    assert [
        i
        for i, _ in pages.job_links(sitemap, "https://example.com/sitemap.xml", pattern)
    ] == ["9"]


def test_pages_list_keeps_titled_link_and_stops_at_known_page():
    html = '<a href="/jobs/1"><img></a><a href="/jobs/1">Backend Engineer</a>'
    fetcher = FakeFetcher(
        {
            "https://example.com/jobs": html,
            "https://example.com/jobs?page=2": '<a href="/jobs/2">Old job</a>',
            "https://example.com/jobs?page=3": '<a href="/jobs/3">Older job</a>',
        }
    )
    config = {
        "list_urls": ["https://example.com/jobs"],
        "page_param": "page",
        "job_link": r"^https://example\.com/jobs/(\d+)",
    }
    listing = pages.list_postings(ctx_for(fetcher, config=config, known={"2"}), None)
    assert {s.external_id: s.title for s in listing.summaries} == {
        "1": "Backend Engineer",
        "2": "Old job",
    }
    assert "https://example.com/jobs?page=3" not in fetcher.requests


def test_pages_counted_from_zero():
    config = {"page_param": "p", "first_page": 0}
    assert (
        pages.page_url("https://example.com/jobs.html?q=&p=0", 1, config)
        == "https://example.com/jobs.html?q=&p=0"
    )
    assert (
        pages.page_url("https://example.com/jobs.html?q=&p=0", 2, config)
        == "https://example.com/jobs.html?q=&p=1"
    )
    assert pages.page_url(
        "https://example.com/jobs",
        3,
        {"page_url": "https://example.com/jobs/page/{page}/"},
    ) == ("https://example.com/jobs/page/3/")


def test_job_posting_inside_a_web_page():
    ld = {
        "@type": "WebPage",
        "name": "AI Engineer Job in Tokyo",
        "mainEntity": {
            "@type": "JobPosting",
            "title": "AI Engineer",
            "hiringOrganization": {"name": "Robert Half"},
        },
    }
    html = f'<script type="application/ld+json">{json.dumps(ld)}</script>'
    summary = pages.parse_job_page(
        html,
        Summary("1", "https://example.com/jobs/1", "link text", from_link=True),
        {},
    )
    assert (summary.title, summary.company) == ("AI Engineer", "Robert Half")


def test_job_posting_pay_in_words_is_no_pay():
    ld = {
        "@type": "JobPosting",
        "title": "SAP Consultant",
        "baseSalary": {
            "currency": "renminbi",
            "value": {"value": "Competitive", "unitText": "YEAR"},
        },
    }
    html = f'<script type="application/ld+json">{json.dumps(ld)}</script>'
    summary = pages.parse_job_page(
        html,
        Summary("1", "https://example.com/jobs/1", "link text", from_link=True),
        {},
    )
    assert "pay_min" not in summary.fields


def test_job_posting_json_ld():
    ld = {
        "@context": "https://schema.org",
        "@type": "JobPosting",
        "title": "Platform Engineer",
        "hiringOrganization": {"@type": "Organization", "name": "Acme KK"},
        "jobLocation": [
            {"address": {"addressLocality": "Osaka", "addressCountry": {"name": "JP"}}}
        ],
        "jobLocationType": "TELECOMMUTE",
        "employmentType": ["FULL_TIME"],
        "datePosted": "2026-10-01",
        "baseSalary": {
            "currency": "JPY",
            "value": {"minValue": 7000000, "maxValue": 9000000, "unitText": "YEAR"},
        },
        "description": "<p>Build things</p>",
    }
    html = f'<html><script type="application/ld+json">{json.dumps({"@graph": [ld]})}</script></html>'
    summary = pages.parse_job_page(
        html,
        Summary("1", "https://example.com/jobs/1", "link text", from_link=True),
        {},
    )
    assert summary.title == "Platform Engineer" and summary.company == "Acme KK"
    assert summary.location == "Osaka, JP; Remote"
    assert (
        summary.fields["pay_min"] == 7_000_000
        and summary.fields["employment_type"] == "FULL_TIME"
    )
    assert not summary.from_link


def test_job_posting_json_ld_inside_comment_markers():
    ld = {
        "@type": "JobPosting",
        "title": "Frontend Engineer",
        "hiringOrganization": {"name": "GPlus Media K.K."},
    }
    html = f'<html><script type="application/ld+json">\n    //<!--\n    {json.dumps(ld)}\n    //-->\n</script></html>'
    summary = pages.parse_job_page(
        html,
        Summary("1", "https://example.com/jobs/1", "link text", from_link=True),
        {},
    )
    assert (
        summary.title == "Frontend Engineer" and summary.company == "GPlus Media K.K."
    )


@pytest.mark.parametrize(
    ("region", "place"),
    [
        ("JP-13", "Ebisu, Tokyo, JP"),
        ("JP-01", "Ebisu, Hokkaido, JP"),
        ("JP-47", "Ebisu, Okinawa, JP"),
        ("Kanagawa", "Ebisu, Kanagawa, JP"),
    ],
)
def test_job_posting_prefecture_codes_become_names(region, place):
    ld = {
        "@type": "JobPosting",
        "title": "Engineer",
        "jobLocation": {
            "address": {
                "addressLocality": "Ebisu",
                "addressRegion": region,
                "addressCountry": "JP",
            }
        },
    }
    html = f'<script type="application/ld+json">{json.dumps(ld)}</script>'
    assert (
        pages.parse_job_page(
            html, Summary("1", "https://example.com/1", "x"), {}
        ).location
        == place
    )


def test_hn_comment_first_line():
    summary = hn._summary(
        {"id": 5, "text": "Acme | Backend Engineer | Tokyo | REMOTE<p>We build...</p>"},
        "2026-10-01T15:00:00Z",
    )
    assert summary.company == "Acme"
    assert summary.title == "Backend Engineer"
    assert summary.location == "Tokyo | REMOTE"
    assert summary.url == "https://news.ycombinator.com/item?id=5"


@pytest.mark.parametrize(
    ("first_line", "location"),
    [
        (
            "KSC Trading | Senior Backend Engineer | Remote | Full-Time | $200k to $250k USD",
            "Remote",
        ),
        (
            "ALBERT | Principal Engineer | REMOTE ALMOST ANYWHERE IN THE WORLD | up to ~ $750k",
            "REMOTE ALMOST ANYWHERE IN THE WORLD",
        ),
        (
            "Spade | Engineer | ONSITE NYC or REMOTE (US/Can) | https://spade.com | Series B",
            "ONSITE NYC or REMOTE (US/Can)",
        ),
        (
            "Hedge (YC) | Engineer | San Francisco | ONSITE | 150K-250K + 1-3% equity | No visa sponsorship",
            "San Francisco | ONSITE",
        ),
        # a place sharing a segment with terms keeps the place
        (
            "New Lantern | https://newlantern.ai | Full time in San Francisco, CA (ONSITE)",
            "in San Francisco, CA (ONSITE)",
        ),
        ("Acme | Engineer | Full Time, Remote India", "Remote India"),
        (
            "Acme | Full-time | INTERNS , HYBRID/REMOTE, Zurich, Switzerland | VISA possible",
            "HYBRID/REMOTE, Zurich, Switzerland",
        ),
    ],
)
def test_hn_location_leaves_out_pay_links_and_terms(first_line, location):
    assert (
        hn._summary({"id": 1, "text": first_line}, "2026-10-01T15:00:00Z").location
        == location
    )


def test_remoteok_skips_legal_notice():
    data = [
        {"legal": "terms"},
        {
            "id": 1,
            "position": "Dev",
            "company": "X",
            "url": "https://remoteok.com/remote-jobs/1",
            "salary_min": 0,
            "salary_max": 0,
            "epoch": 1_790_000_000,
        },
    ]
    summaries = json_apis._remoteok(data)
    assert len(summaries) == 1 and summaries[0].fields == {}


def test_categories_keep_only_listed_ones():
    url = "https://www.workingnomads.com/api/exposed_jobs/"
    fetcher = FakeFetcher(
        {
            url: [
                {
                    "url": "https://www.workingnomads.com/jobs/dev",
                    "title": "Backend Developer",
                    "category_name": "Development",
                },
                {
                    "url": "https://www.workingnomads.com/jobs/seo",
                    "title": "SEO Strategist",
                    "category_name": "Marketing",
                },
            ]
        }
    )
    ctx = ctx_for(
        fetcher, {"api": "workingnomads", "url": url, "categories": ["Development"]}
    )
    listing = json_apis.list_postings(ctx, None)
    assert [s.title for s in listing.summaries] == ["Backend Developer"]


def test_several_searches_merge_by_id():
    url = "https://jobicy.com/api/v2/remote-jobs"
    job = lambda n, geo: {
        "id": n,
        "url": f"https://jobicy.com/jobs/{n}",
        "jobTitle": f"Job {n}",
        "jobGeo": geo,
    }
    fetcher = FakeFetcher(
        {
            f"{url}?industry=dev": {"jobs": [job(1, "Anywhere"), job(2, "APAC")]},
            f"{url}?geo=japan&industry=dev": {
                "jobs": [job(2, "APAC"), job(3, "Japan")]
            },
        }
    )
    ctx = ctx_for(
        fetcher,
        {
            "api": "jobicy",
            "url": url,
            "params": [{"industry": "dev"}, {"geo": "japan", "industry": "dev"}],
        },
    )
    listing = json_apis.list_postings(ctx, None)
    assert sorted(s.external_id for s in listing.summaries) == ["1", "2", "3"]
    assert len(fetcher.requests) == 2


def test_feed_place_line_after_the_teaser():
    entry = {
        "title": "Senior Engineer",
        "link": "https://startup.jobs/senior-engineer-1",
        "summary": "We build things. Key...\n\nSan Francisco, California, U.S. · $150,000 · $400,000 per year",
    }
    assert (
        rss._summary(entry, {"location_in_text": True}).location
        == "San Francisco, California, U.S."
    )
    assert (
        rss._summary(
            entry | {"summary": "Only a teaser..."}, {"location_in_text": True}
        ).location
        == ""
    )


def test_feed_title_with_the_company_after_at():
    entry = {
        "title": "Head of Data at Chess.com",
        "link": "https://example.com/1",
        "author": "Chess.com",
    }
    summary = rss._summary(entry, {"title_format": "title at company"})
    assert (summary.title, summary.company) == ("Head of Data", "Chess.com")


def test_feed_title_with_the_company_after_a_comma_and_the_place_first():
    config = {"title_format": "title, company", "location_first_line": True}
    entry = {
        "title": "Software Engineer, Full Stack (Python, Rust), Gridnaut Recruiting",
        "link": "https://example.com/1",
        "summary": "Remote (UK / EU), Remote (UK / EU), Remote (UK / EU)\n\nWe are hiring.",
    }
    summary = rss._summary(entry, config)
    assert (summary.title, summary.company) == (
        "Software Engineer, Full Stack (Python, Rust)",
        "Gridnaut Recruiting",
    )
    assert summary.location == "Remote (UK / EU)"  # repeated place fields collapse
    summary = rss._summary(
        entry | {"title": "Back-End Python Engineer, ActivePrime, Inc."}, config
    )
    assert (summary.title, summary.company) == (
        "Back-End Python Engineer",
        "ActivePrime, Inc.",
    )


def test_feed_company_field_that_also_holds_the_place():
    entry = {
        "title": "Staff Software Engineer",
        "link": "https://example.com/1",
        "author": "Samsara<br>⚲&nbsp;Canada",
    }
    summary = rss._summary(entry, {"company_place_split": "<br>"})
    assert (summary.company, summary.location) == ("Samsara", "Canada")


def test_a_feed_can_send_every_entry_to_its_job_page():
    entry = {
        "title": "Machine Learning Engineer at Twilio",
        "link": "https://example.com/1",
        "summary": "x" * 600,
    }
    assert rss._summary(entry, {}).description == "x" * 600  # long enough: no job page
    assert (
        rss._summary(entry, {"fetch_job_page": True}).description is None
    )  # the runner fetches the page


def test_a_feed_only_source_keeps_even_a_short_teaser():
    entry = {
        "title": "Senior Engineer",
        "link": "https://startup.jobs/senior-engineer-1",
        "summary": "We build things.",
    }
    assert (
        rss._summary(entry, {}).description is None
    )  # short: the runner would fetch the job page
    assert rss._summary(entry, {"feed_only": True}).description == "We build things."


def test_feed_title_with_a_prefix_cut_off():
    entry = {
        "title": "Remote Backend Engineer (Mid/Senior), Maps at Wheely",
        "link": "https://example.com/1",
        "company": "Wheely",
    }
    config = {
        "title_format": "title at company",
        "title_prefix": "Remote ",
        "company_field": "company",
    }
    summary = rss._summary(entry, config)
    assert (summary.title, summary.company) == (
        "Backend Engineer (Mid/Senior), Maps",
        "Wheely",
    )


def test_detail_browser_sends_job_pages_through_the_browser():
    assert detail_loader(json_apis, {}) is json_apis
    assert (
        detail_loader(json_apis, {"detail_browser": True}).__name__
        == "jobfinder.collectors.browser"
    )


def test_amazon_date():
    assert json_apis._amazon_date("October  7, 2026") == "2026-10-07"


def _techinasia_hit(n: int, **extra: Any) -> dict[str, Any]:
    return {
        "id": f"id-{n}",
        "title": f"Job {n}",
        "company": json.dumps({"name": "Mobius Digital"}),
        "city": {"name": "Jakarta", "country_name": "Indonesia"},
        "work_arrangement": "remote",
        "published_at": "2026-10-08 06:51:01",
        "description": "<p>Build things</p>",
        "job_type": {"name": "Full-time"},
        "position": {"name": "Software Engineer"},
    } | extra


def test_techinasia_hits():
    summary, onsite = json_apis._techinasia(
        {
            "hits": [
                _techinasia_hit(1),
                _techinasia_hit(
                    2,
                    work_arrangement="on-site",
                    city={"name": "Tokyo", "country_name": "Japan"},
                ),
            ]
        }
    )
    assert (summary.url, summary.company, summary.location, summary.posted_at) == (
        "https://www.techinasia.com/jobs/id-1",
        "Mobius Digital",
        "Jakarta, Indonesia; Remote",
        "2026-10-08T06:51:01+00:00",
    )
    assert summary.fields == {
        "employment_type": "Full-time",
        "category": "Software Engineer",
    }
    assert onsite.location == "Tokyo, Japan"


def test_a_body_makes_the_search_a_post_with_the_page_merged_in():
    url = "https://example-dsn.algolia.net/1/indexes/job_postings/query"
    fetcher = FakeFetcher(
        {f"{url}#page=0": {"hits": [_techinasia_hit(1)]}, f"{url}#page=1": {"hits": []}}
    )
    ctx = ctx_for(
        fetcher,
        {
            "api": "techinasia",
            "url": url,
            "body": {"filters": "work_arrangement:remote"},
        },
    )
    listing = json_apis.list_postings(ctx, None)
    assert [s.external_id for s in listing.summaries] == ["id-1"]
    assert fetcher.bodies == [
        {"filters": "work_arrangement:remote", "page": 0},
        {"filters": "work_arrangement:remote", "page": 1},
    ]


@pytest.mark.parametrize(
    ("url", "board"),
    [
        (
            "https://jobs.lever.co/Acme/123-abc/apply?lever-source=x",
            ("lever", "acme", {}),
        ),
        (
            "https://boards.greenhouse.io/embed/job_board/js?for=hdeen",
            ("greenhouse", "hdeen", {}),
        ),
        (
            "https://job-boards.greenhouse.io/paidyinc/jobs/1",
            ("greenhouse", "paidyinc", {}),
        ),
        ("https://jobs.ashbyhq.com/notion", ("ashby", "notion", {})),
        ("https://apply.workable.com/j/ABC123", None),
        (
            "https://jobs.smartrecruiters.com/BoschGroup/744000166402553-engineer",
            ("smartrecruiters", "boschgroup", {}),
        ),
        (
            "https://careers.smartrecruiters.com/Visa/tech",
            ("smartrecruiters", "visa", {}),
        ),
        ("https://www.smartrecruiters.com/blog/hiring", None),
        (
            "https://rakuten.wd1.myworkdayjobs.com/en-US/RakutenInc/job/Tokyo/X_1",
            (
                "workday",
                "rakuten.wd1.myworkdayjobs.com/RakutenInc",
                {
                    "host": "rakuten.wd1.myworkdayjobs.com",
                    "tenant": "rakuten",
                    "site": "RakutenInc",
                },
            ),
        ),
        (
            "https://3m.wd1.myworkdayjobs.com/en/Search/job/Tokyo/X_1",
            (
                "workday",
                "3m.wd1.myworkdayjobs.com/Search",
                {"host": "3m.wd1.myworkdayjobs.com", "tenant": "3m", "site": "Search"},
            ),
        ),
        ("https://3m.wd1.myworkdayjobs.com/es", None),
        ("https://3m.wd1.myworkdayjobs.com/robots.txt", None),
        ("https://boards.greenhouse.io/robots.txt", None),
        ("https://jobs.lever.co/tx-inc.com", ("lever", "tx-inc.com", {})),
        ("https://example.com/careers", None),
    ],
)
def test_board_from_url(url, board):
    assert board_from_url(url) == board
