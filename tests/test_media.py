"""Product images and video links in prospect emails."""

from __future__ import annotations

import base64

import pytest
from sqlalchemy.orm import Session
from test_accounts import login, platform  # noqa: F401  (fixture)
from test_outbound import FakeSender, approved_draft, outbound_service

from marketingiq.application.errors import ConflictError
from marketingiq.application.media import (
    ProductMediaService,
    email_media,
    sniff_image,
    youtube_id,
)
from marketingiq.application.tenant import TenantContext
from marketingiq.domain.models import MembershipRole, Product
from marketingiq.domain.outbound import EmailMedia
from marketingiq.infrastructure.outbound import html_email, media_text

# A 1x1 transparent PNG.
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
)
PNG_B64 = base64.b64encode(PNG).decode()


def test_image_type_comes_from_the_file_contents():
    assert sniff_image(PNG) == "image/png"
    assert sniff_image(b"\xff\xd8\xff\xe0rest") == "image/jpeg"
    assert sniff_image(b"<svg onload=alert(1)>") is None
    assert sniff_image(b"RIFF\x00\x00\x00\x00WEBPVP8 ") == "image/webp"


def test_youtube_links_are_recognised():
    vid = "dQw4w9WgXcQ"
    for url in (
        f"https://www.youtube.com/watch?v={vid}&t=10s",
        f"https://youtu.be/{vid}",
        f"https://youtube.com/shorts/{vid}",
        f"https://www.youtube.com/embed/{vid}",
    ):
        assert youtube_id(url) == vid
    assert youtube_id("https://vimeo.com/123") is None
    assert youtube_id("https://evil.test/watch?v=dQw4w9WgXcQ") is None


def _service(session, seeded, role=MembershipRole.MARKETING_USER):
    tenant = TenantContext(seeded["organization"].id, seeded["user"].id, role)
    return ProductMediaService(session, tenant)


def test_upload_rules_and_choice_per_email(session, monkeypatch):
    from test_campaigns import seed_campaign

    seeded = seed_campaign(session)
    product_id = seeded["product"].id
    svc = _service(session, seeded)
    with pytest.raises(ConflictError, match="MEDIA_IMAGE_INVALID"):
        svc.add_image(product_id, base64.b64encode(b"<html>not an image</html>").decode())
    with pytest.raises(ConflictError, match="MEDIA_IMAGE_TOO_LARGE"):
        svc.add_image(product_id, base64.b64encode(PNG + b"\0" * 1_600_000).decode())
    with pytest.raises(ConflictError, match="MEDIA_VIDEO_LINK_INVALID"):
        svc.add_video(product_id, "http://insecure.test/video")

    image = svc.add_image(
        product_id, "data:image/png;base64," + PNG_B64, title="Dashboard", include_by_default=True
    )
    video = svc.add_video(product_id, "https://youtu.be/dQw4w9WgXcQ", title="Watch the demo")
    assert image.content_type == "image/png" and image.position == 0 and video.position == 1

    monkeypatch.setenv("MARKETINGIQ_PUBLIC_URL", "https://app.example.test/")
    org = seeded["organization"].id
    defaults = email_media(session, org, product_id, None)
    assert defaults == (
        EmailMedia("IMAGE", "Dashboard", f"https://app.example.test/media/{image.id}", None),
    )
    chosen = email_media(session, org, product_id, [video.id])
    assert chosen[0].image_url == "https://img.youtube.com/vi/dQw4w9WgXcQ/hqdefault.jpg"
    assert email_media(session, org, product_id, []) == ()
    with pytest.raises(ConflictError, match="MEDIA_NOT_FOUND"):
        email_media(session, org, product_id, ["not-a-real-id"])

    monkeypatch.delenv("MARKETINGIQ_PUBLIC_URL")
    # Without a public address an image could not load, so it is left out.
    assert email_media(session, org, product_id, [image.id]) == ()

    from marketingiq.application.errors import AuthorizationError

    with pytest.raises(AuthorizationError):
        _service(session, seeded, MembershipRole.READ_ONLY).add_video(
            product_id, "https://youtu.be/dQw4w9WgXcQ"
        )


def test_email_html_shows_pictures_and_video_previews():
    media = (
        EmailMedia("IMAGE", "Dashboard <view>", "https://app.test/media/1", None),
        EmailMedia("VIDEO", "Watch the demo", "https://img.youtube.com/vi/x/hqdefault.jpg", "https://youtu.be/x"),
        EmailMedia("VIDEO", "Product tour", None, "https://vimeo.com/1"),
    )
    page = html_email("Hello,\n\nShort intro.", None, None, "en", media)
    assert 'src="https://app.test/media/1"' in page and "Dashboard &lt;view&gt;" in page
    assert '<a href="https://youtu.be/x"><img' in page and "&#9654; Watch the demo" in page
    assert 'href="https://vimeo.com/1"' in page and "&#9654; Product tour" in page
    assert page.index("Short intro.") < page.index("media/1")
    assert media_text(media) == (
        "Watch the demo: https://youtu.be/x\nProduct tour: https://vimeo.com/1"
    )


def test_sent_email_carries_chosen_media(session, monkeypatch):
    from test_campaigns import seed_campaign

    monkeypatch.setenv("MARKETINGIQ_PUBLIC_URL", "https://app.example.test")
    seeded = seed_campaign(session)
    video = _service(session, seeded).add_video(
        seeded["product"].id, "https://youtu.be/dQw4w9WgXcQ", title="Watch the demo"
    )
    sender = FakeSender()
    draft, _ = approved_draft(session, seeded)
    outbound_service(session, seeded, sender).send(
        seeded["relationship"].id,
        draft.id,
        provider_key="SMTP",
        idempotency_key="media-key-001",
        media_ids=[video.id],
    )
    assert sender.calls[0].media[0].link_url == "https://youtu.be/dQw4w9WgXcQ"


def test_images_are_served_publicly_and_safely(platform):  # noqa: F811
    client = platform["client"]
    with Session(platform["engine"]) as session:
        product = Product(organization_id=platform["home_id"], name="CardIQ", slug="cardiq")
        session.add(product)
        session.commit()
        product_id = product.id
    owner = login(client, "owner@platform.test")
    base = f"/api/v1/organizations/{platform['home_id']}/products/{product_id}/media"
    added = client.post(base, headers=owner, json={"kind": "IMAGE", "data": PNG_B64})
    assert added.status_code == 201, added.text
    media_id = added.json()["id"]
    image = client.get(f"/media/{media_id}")
    assert image.status_code == 200 and image.content == PNG
    assert image.headers["content-type"] == "image/png"
    assert image.headers["x-content-type-options"] == "nosniff"
    video = client.post(
        base, headers=owner, json={"kind": "VIDEO", "link_url": "https://youtu.be/dQw4w9WgXcQ"}
    ).json()
    assert client.get(f"/media/{video['id']}").status_code == 404
    assert client.get("/media/unknown").status_code == 404
    assert [m["kind"] for m in client.get(base, headers=owner).json()] == ["IMAGE", "VIDEO"]
    assert client.delete(f"{base}/{media_id}", headers=owner).status_code == 204
    assert client.get(f"/media/{media_id}").status_code == 404
