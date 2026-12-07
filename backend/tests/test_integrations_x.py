from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.agents.pipeline import FactCheckPipeline
from app.api.routes import get_pipeline
from app.config import Settings
from app.corpus.qdrant_store import CorpusStore
from app.integrations.x_client import (
    XAccountConfig,
    XAccountUpsertRequest,
    XInspectRequest,
    XRadarService,
    assess_x_post,
    fetch_tweet_by_url,
    get_x_radar_service,
    parse_x_status_url,
)
from app.main import create_app


def _make_settings(tmp_path: Path, **overrides) -> Settings:
    return Settings(
        DEMO_MODE=True,
        OPENAI_API_KEY="",
        QDRANT_MODE="memory",
        AUTO_SEED_DEMO_CORPUS=True,
        X_RADAR_ENABLED=False,
        X_RADAR_STATE_PATH=str(tmp_path / "x_radar_state.json"),
        **overrides,
    )


def test_parse_x_status_url_supports_variants():
    p1 = parse_x_status_url("https://x.com/XavierEspot/status/1899999999999999999?s=20")
    assert p1 is not None
    assert p1.handle == "XavierEspot"
    assert p1.tweet_id == "1899999999999999999"
    assert p1.canonical_url == "https://x.com/XavierEspot/status/1899999999999999999"

    p2 = parse_x_status_url("https://mobile.twitter.com/GovernAndorra/status/1234567890")
    assert p2 is not None
    assert p2.handle == "GovernAndorra"
    assert p2.canonical_url == "https://x.com/GovernAndorra/status/1234567890"

    p3 = parse_x_status_url("https://x.com/i/web/status/987654321")
    assert p3 is not None
    assert p3.handle == ""
    assert p3.tweet_id == "987654321"

    assert parse_x_status_url("El tipus general de l'IGI és del 4,5%.") is None


@pytest.mark.asyncio
async def test_fetch_tweet_by_url_uses_fxtwitter_and_oembed_fallbacks(tmp_path: Path):
    settings = _make_settings(tmp_path)
    parsed = parse_x_status_url("https://x.com/GovernAndorra/status/111222333")
    assert parsed is not None

    # 1) FxTwitter success with quoted tweet
    def fx_handler(request: httpx.Request) -> httpx.Response:
        if "api.fxtwitter.com" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "tweet": {
                        "id": "111222333",
                        "url": "https://x.com/GovernAndorra/status/111222333",
                        "text": "Hem destinat 15 milions d'euros a habitatge assequible. https://t.co/abc123",
                        "created_at": "2026-12-01T10:00:00Z",
                        "author": {"name": "Govern d'Andorra", "screen_name": "GovernAndorra"},
                        "quote": {
                            "text": "El preu del lloguer ha pujat un 12% en un any.",
                            "author": {"name": "Concòrdia", "screen_name": "Concordia_AD"},
                        },
                    }
                },
            )
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(fx_handler)) as client:
        data = await fetch_tweet_by_url(parsed, settings, client=client)
    assert data["extraction_method"] == "fxtwitter"
    assert "15 milions" in data["text"]
    assert "t.co" not in data["text"]
    assert data["quoted_author"] == "Concòrdia (@Concordia_AD)"
    assert "12%" in (data["quoted_text"] or "")

    # 2) Fallback to official oEmbed when FxTwitter fails
    def oembed_handler(request: httpx.Request) -> httpx.Response:
        if "publish.twitter.com/oembed" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "author_name": "Xavier Espot",
                    "author_url": "https://twitter.com/XavierEspot",
                    "url": "https://twitter.com/XavierEspot/status/111222333",
                    "html": '<blockquote class="twitter-tweet"><p>L&#39;IGI general es mant&eacute; al 4,5% a Andorra.</p></blockquote>',
                },
            )
        return httpx.Response(503)

    async with httpx.AsyncClient(transport=httpx.MockTransport(oembed_handler)) as client:
        oembed_data = await fetch_tweet_by_url(parsed, settings, client=client)
    assert oembed_data["extraction_method"] == "twitter_oembed"
    assert "4,5%" in oembed_data["text"]
    assert oembed_data["author_name"] == "Xavier Espot"


def test_assess_x_post_filters_greetings_and_flags_political_claims():
    monitored = XAccountConfig(
        handle="GovernAndorra",
        display_name="Govern d'Andorra",
        role="Institució oficial",
        category="institucio",
        party="Govern d'Andorra",
    )

    greeting = assess_x_post(
        text="Bon dia Andorra! Moltes felicitats i bon cap de setmana a tothom.",
        author_handle="GovernAndorra",
        author_name="Govern d'Andorra",
        monitored_account=monitored,
    )
    assert greeting["is_political_claim"] is False
    assert greeting["controversy_score"] == 0

    claim = assess_x_post(
        text="Hem aprovat pròrrogues de lloguer i destinat 15 milions d'euros a habitatge assequible aquest 2026.",
        author_handle="GovernAndorra",
        author_name="Govern d'Andorra",
        monitored_account=monitored,
    )
    assert claim["is_political_claim"] is True
    assert claim["is_verifiable_claim"] is True
    assert claim["controversy_score"] >= 60
    assert "Govern d'Andorra" in claim["detected_actors"]


@pytest.mark.asyncio
async def test_x_radar_scan_rss_bridge_and_x_api_v2(tmp_path: Path):
    # Test RSS bridge mode
    rss_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel><title>@XavierEspot</title>
      <item>
        <title>L'Acord d'Associació preserva el tipus general de l'IGI al 4,5% i no obliga a pujar l'IRPF.</title>
        <description>L'Acord d'Associació preserva el tipus general de l'IGI al 4,5% i no obliga a pujar l'IRPF.</description>
        <link>https://x.com/XavierEspot/status/555666777</link>
        <pubDate>Tue, 01 Dec 2026 12:00:00 GMT</pubDate>
      </item>
      <item>
        <title>Bon dia a tothom!</title>
        <description>Bon dia a tothom!</description>
        <link>https://x.com/XavierEspot/status/555666778</link>
        <pubDate>Tue, 01 Dec 2026 08:00:00 GMT</pubDate>
      </item>
    </channel></rss>
    """

    def rss_handler(request: httpx.Request) -> httpx.Response:
        if "XavierEspot" in str(request.url):
            return httpx.Response(200, text=rss_xml)
        return httpx.Response(200, text="<rss version='2.0'><channel></channel></rss>")

    rss_settings = _make_settings(
        tmp_path,
        X_RSS_BRIDGE_URL="https://rss.example.test/twitter/user/{handle}",
    )
    service = XRadarService(settings=rss_settings)
    assert service.provider_mode == "rss_bridge"

    async with httpx.AsyncClient(transport=httpx.MockTransport(rss_handler)) as client:
        summary = await service.scan_watchlist(client=client)

    assert summary.status == "ok"
    assert summary.fetched_posts == 2
    assert summary.controversial_posts == 1

    controversial = service.list_posts(kind="controversial")
    assert controversial.total == 1
    assert controversial.items[0].tweet_id == "555666777"
    assert controversial.items[0].source_badge == "X / Piulada"

    # Test X API v2 mode
    api_settings = _make_settings(
        tmp_path / "api",
        X_BEARER_TOKEN="test-bearer-token",
    )
    api_service = XRadarService(settings=api_settings)
    assert api_service.provider_mode == "x_api_v2"

    def api_handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("authorization") == "Bearer test-bearer-token"
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": "999888777",
                        "author_id": "u1",
                        "text": "El Govern defensa que el pressupost redueix el dèficit en 12 milions d'euros.",
                        "created_at": "2026-12-02T09:30:00Z",
                    }
                ],
                "includes": {
                    "users": [
                        {"id": "u1", "name": "Govern d'Andorra", "username": "GovernAndorra"}
                    ]
                },
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(api_handler)) as client:
        api_summary = await api_service.scan_watchlist(client=client)

    assert api_summary.status == "ok"
    assert api_summary.fetched_posts == 1
    assert api_summary.controversial_posts == 1
    assert Path(api_settings.x_radar_state_path).exists()
    persisted = json.loads(Path(api_settings.x_radar_state_path).read_text(encoding="utf-8"))
    assert "x-999888777" in persisted["posts"]


def test_x_api_routes_end_to_end_with_demo_pipeline(tmp_path: Path):
    settings = _make_settings(tmp_path)
    store = CorpusStore(settings=settings)
    pipeline = FactCheckPipeline(settings=settings, store=store)
    x_service = XRadarService(settings=settings)

    app = create_app()
    app.dependency_overrides[get_pipeline] = lambda: pipeline
    app.dependency_overrides[get_x_radar_service] = lambda: x_service
    client = TestClient(app)

    # 1) Watchlist accounts loaded from config/x_accounts.yaml
    acc_resp = client.get("/api/integrations/x/accounts")
    assert acc_resp.status_code == 200
    acc_data = acc_resp.json()
    assert acc_data["provider_mode"] == "manual_only"
    handles = {a["handle"] for a in acc_data["accounts"]}
    assert {"GovernAndorra", "XavierEspot", "ConsellGeneral", "ImmaTorFaus"}.issubset(handles)

    # 2) Add custom political account
    add_resp = client.post(
        "/api/integrations/x/accounts",
        json={
            "handle": "@CerniEscale",
            "display_name": "Cerni Escalé",
            "role": "President del grup parlamentari Concòrdia",
            "category": "parlament",
            "party": "Concòrdia",
        },
    )
    assert add_resp.status_code == 200
    assert add_resp.json()["handle"] == "CerniEscale"

    # 3) Inspect raw tweet text
    inspect_resp = client.post(
        "/api/integrations/x/inspect",
        json={
            "url_or_text": "La llei de l'IGI estableix un tipus general del 4,5% a Andorra.",
            "author_handle": "@GovernAndorra",
        },
    )
    assert inspect_resp.status_code == 200
    inspected = inspect_resp.json()
    assert inspected["source_badge"] == "X / Piulada"
    assert inspected["is_political_claim"] is True
    assert inspected["is_verifiable_claim"] is True

    # 4) Verify tweet end-to-end & auto-save to X Radar
    verify_resp = client.post(
        "/api/integrations/x/verify",
        json={
            "url_or_text": "La llei de l'IGI estableix un tipus general del 4,5% a Andorra.",
            "author_handle": "@GovernAndorra",
            "save_to_radar": True,
        },
    )
    assert verify_resp.status_code == 200
    verify_data = verify_resp.json()
    assert verify_data["post"]["source_badge"] == "X / Piulada"
    assert verify_data["report"]["total_claims"] >= 1

    # 5) Captured tweet appears in controversial X Radar feed
    posts_resp = client.get("/api/integrations/x/posts?kind=controversial")
    assert posts_resp.status_code == 200
    posts_data = posts_resp.json()
    assert posts_data["total"] == 1
    assert posts_data["items"][0]["author_handle"] == "GovernAndorra"

    # 6) Manual-only scan reports honest status
    scan_resp = client.post("/api/integrations/x/radar/scan")
    assert scan_resp.status_code == 200
    assert scan_resp.json()["status"] == "manual_only"
