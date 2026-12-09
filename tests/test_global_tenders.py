"""Worldwide tenders: free official sources, matched to each radar's words, once a day."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from test_opportunities import FakeSource, seed

from marketingiq.application.errors import ConflictError
from marketingiq.application.opportunities import (
    OpportunityService,
    Sources,
    run_global_tenders,
)
from marketingiq.infrastructure.global_tenders import (
    CanadaBuysNotices,
    SAMGovNotices,
    TEDNotices,
    UKFindATender,
    WorldBankWorldwide,
    run_sources,
)
from marketingiq.infrastructure.opportunity_sources import FoundOpportunity

NOW = datetime(2026, 12, 9, 2, 23, tzinfo=UTC)


def client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_ted_builds_a_full_text_query_and_reads_multilingual_fields():
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"notices": [
            {"publication-number": "812345-2026",
             "notice-title": {"deu": "Lkw-Terminbuchung", "eng": "Truck appointment system"},
             "buyer-name": {"deu": ["Hafen Hamburg"]}, "buyer-country": ["DEU"],
             "deadline-date-lot": ["2027-01-20+01:00"], "publication-date": "2026-12-08+01:00"},
            {"publication-number": "800000-2026", "notice-title": {"eng": "Closed one"},
             "deadline-date-lot": ["2026-11-01+01:00"]},
        ]})

    items = TEDNotices(client(handler)).search(["truck appointment", "مواعيد"], NOW)
    query = sent[0]["query"]
    assert 'FT~"truck appointment"' in query and "مواعيد" not in query
    assert "publication-date>=20261206" in query and sent[0]["scope"] == "ACTIVE"
    assert [i.title for i in items] == ["Truck appointment system"]
    item = items[0]
    assert item.buyer_name == "Hafen Hamburg" and item.country == "DEU"
    assert item.deadline_at == datetime(2027, 1, 20, tzinfo=UTC)
    assert item.url == "https://ted.europa.eu/en/notice/-/detail/812345-2026"


def test_uk_feed_is_fetched_once_paged_and_filtered_locally():
    calls = []

    def handler(request):
        calls.append(dict(request.url.params))
        if "cursor" not in request.url.params:
            return httpx.Response(200, json={"cursor": "abc", "releases": [
                {"id": "031000-2026", "date": "2026-12-08T10:00:00Z",
                 "buyer": {"name": "Port of Tyne"},
                 "tender": {"title": "Gate automation and OCR", "status": "active",
                            "tenderPeriod": {"endDate": "2027-01-10T12:00:00Z"},
                            "value": {"amount": 250000, "currency": "GBP"}}},
                {"id": "031001-2026", "tender": {"title": "School meals", "status": "active"}},
            ]})
        return httpx.Response(200, json={"releases": [
            {"id": "031002-2026", "tender": {"title": "Gate automation (closed)",
                                             "status": "complete"}},
        ]})

    source = UKFindATender(client(handler))
    first = source.search(["gate automation"], NOW)
    second = source.search(["school meals"], NOW)
    assert len(calls) == 2  # one paged fetch serves every product
    assert calls[0]["stages"] == "tender" and calls[0]["updatedFrom"] == "2026-12-06T02:23:00"
    assert [i.external_id for i in first] == ["031000-2026"]
    assert first[0].value_text == "250,000 GBP" and first[0].buyer_name == "Port of Tyne"
    assert [i.title for i in second] == ["School meals"]


def test_canadabuys_csv_columns_are_found_by_prefix():
    csv_text = (
        "﻿title-titre-eng,title-titre-fra,referenceNumber-numeroReference,"
        "tenderClosingDate-appelOffresDateCloture,noticeURL-URLavis-eng,"
        "contractingEntityName-nomEntitContractante-eng,tenderDescription-descriptionAppelOffres-eng\n"
        "Yard management system,Systeme,cb-1-1,2027-02-01,https://canadabuys.canada.ca/x/1,"
        "Transport Canada,Container yard and gate software\n"
        "Office chairs,Chaises,cb-2-2,2027-02-01,,PSPC,Chairs\n"
    )
    source = CanadaBuysNotices(client(lambda r: httpx.Response(200, content=csv_text.encode())))
    items = source.search(["yard management"], NOW)
    assert len(items) == 1 and items[0].external_id == "cb-1-1"
    assert items[0].buyer_name == "Transport Canada" and items[0].url.endswith("/x/1")


def test_sam_runs_only_with_a_key_and_failures_become_notes():
    assert SAMGovNotices(api_key="").configured is False
    seen = []

    def handler(request):
        seen.append(dict(request.url.params))
        return httpx.Response(200, json={"opportunitiesData": [
            {"noticeId": "abc", "title": "Port truck scheduling", "responseDeadLine": "2027-01-05",
             "uiLink": "https://sam.gov/opp/abc/view"}]})

    items = SAMGovNotices(api_key="k", client=client(handler)).search(["truck scheduling"], NOW)
    assert items[0].country == "United States" and seen[0]["postedFrom"] == "12/06/2026"

    down = TEDNotices(client(lambda r: httpx.Response(503)))
    found, notes = run_sources([down, SAMGovNotices(api_key="")], ["x"], NOW)
    assert found == []
    assert notes == ["EU (TED) could not be reached today; it will be tried tomorrow."]


def test_world_bank_worldwide_shares_the_radar_dedupe_key():
    radar = FoundOpportunity(source="WORLD_BANK", kind="TENDER", title="T", url=None,
                             external_id="OP1")
    world = FoundOpportunity(source="WB_WORLD", kind="TENDER", title="T", url=None,
                             external_id="OP1")
    assert radar.dedupe_key == world.dedupe_key
    assert WorldBankWorldwide.key == "WB_WORLD"


class StaticSource:
    def __init__(self, key, items):
        self.key = key
        self.items = items
        self.calls = 0

    def search(self, keywords, now):
        self.calls += 1
        return list(self.items)


def test_daily_run_scores_stores_and_lists_separately(session):
    org, admin, product, tenant = seed(session)
    svc = OpportunityService(
        session, tenant, sources=Sources(FakeSource([]), FakeSource([])), clock=lambda: NOW
    )
    profile = svc.save_profile(
        product.id, {"keywords": ["truck appointment"], "exclude_keywords": ["civil works"],
                     "sources": ["WORLD_BANK"]}
    )
    session.commit()
    ted = StaticSource("TED", [
        FoundOpportunity(source="TED", kind="TENDER", title="Lkw-Terminbuchungssystem",
                         url="https://ted.test/1", external_id="1-2026",
                         deadline_at=NOW + timedelta(days=30)),
        FoundOpportunity(source="TED", kind="TENDER", title="Truck appointment civil works",
                         url="https://ted.test/2", external_id="2-2026"),
    ])
    uk = StaticSource("UK_FTS", [
        FoundOpportunity(source="UK_FTS", kind="TENDER", title="Truck appointment system",
                         url="https://uk.test/1", external_id="u1"),
    ])
    mails = []
    totals = run_global_tenders(
        session, global_sources=[ted, uk], now=NOW,
        send_email=lambda to, subject, body: mails.append(body) or True,
    )
    assert totals == {"profiles": 1, "added": 2, "digests": 1, "failed": 0}
    assert "Worldwide tenders" in mails[0]
    titles = {o.title: o for o in svc.list(scope="global")}
    assert set(titles) == {"Lkw-Terminbuchungssystem", "Truck appointment system"}
    assert titles["Lkw-Terminbuchungssystem"].fit_score == 60  # TED full-text match
    assert svc.list(scope="radar") == []
    assert [o.title for o in svc.list(scope="global", source="UK_FTS")] == [
        "Truck appointment system"
    ]

    # Once a day: the job skips, and a manual fetch is refused until tomorrow.
    again = run_global_tenders(session, global_sources=[ted, uk], now=NOW + timedelta(hours=3))
    assert again["profiles"] == 0 and ted.calls == 1
    with pytest.raises(ConflictError, match="GLOBAL_TENDERS_ALREADY_FETCHED_TODAY"):
        svc.run_global(profile.id, [ted])
    later = OpportunityService(session, tenant, clock=lambda: NOW + timedelta(hours=21))
    assert later.run_global(profile.id, [ted, uk])["added"] == 0  # all already stored
