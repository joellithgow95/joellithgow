"""Tests for scripts/migrate_media_urls.py."""

from __future__ import annotations

import httpx
import respx

from scripts.migrate_media_urls import migrate_documents, rewrite_url, rewrite_value


def test_rewrite_url_handles_plain_and_markdown_strings():
    legacy = "https://cms.joellithgow.com/media/iiif/originals/ab12/photo.png/full/1200,/0/default.webp"
    out, suffixes = rewrite_url(legacy)
    assert out == "https://media.joellithgow.com/derivatives/originals/ab12/photo.png/full/1200,/0/default.webp"
    assert suffixes == ["originals/ab12/photo.png/full/1200,/0/default.webp"]

    md = f"Here is ![pic]({legacy}) and ![other](https://example.com/ok.png)."
    out_md, md_suffixes = rewrite_url(md)
    assert "https://media.joellithgow.com/derivatives/originals/ab12/photo.png/full/1200,/0/default.webp" in out_md
    assert "https://example.com/ok.png" in out_md
    assert len(md_suffixes) == 1


def test_rewrite_value_walks_nested_prosemirror_and_image_fields():
    body = {
        "title": "Walk",
        "image": {
            "src": "https://cms.joellithgow.com/media/iiif/originals/a/hero.jpg/full/1200,/0/default.webp",
            "alt": "Hero",
        },
        "body_markdown": {
            "type": "doc",
            "content": [
                {
                    "type": "image",
                    "attrs": {
                        "src": "https://cms.joellithgow.com/media/iiif/originals/b/inline.png/full/800,/0/default.webp"
                    },
                }
            ],
        },
    }
    rewritten, suffixes = rewrite_value(body)
    assert rewritten["image"]["src"].startswith("https://media.joellithgow.com/derivatives/originals/a/hero.jpg/")
    assert rewritten["body_markdown"]["content"][0]["attrs"]["src"].startswith(
        "https://media.joellithgow.com/derivatives/originals/b/inline.png/"
    )
    assert len(suffixes) == 2


@respx.mock
def test_migrate_documents_dry_run_makes_no_writes():
    respx.get("http://cms.local/api/documents").mock(
        return_value=httpx.Response(200, json={"documents": [{"id": "d1"}], "total": 1})
    )
    respx.get("http://cms.local/api/documents/d1").mock(
        return_value=httpx.Response(
            200,
            json={
                "id": "d1",
                "doc_type": "blog_post",
                "slug": "hello",
                "published": True,
                "has_draft": False,
                "body": {
                    "image": {
                        "src": "https://cms.joellithgow.com/media/iiif/originals/a/x.webp/full/1200,/0/default.webp",
                        "alt": "X",
                    }
                },
            },
        )
    )

    with httpx.Client(base_url="http://cms.local") as client:
        changes = migrate_documents(client, apply=False)

    assert len(changes) == 1
    assert changes[0]["slug"] == "hello"
    assert changes[0]["urls_rewritten"] == 1


@respx.mock
def test_migrate_documents_apply_renders_patches_and_republishes():
    respx.get("http://cms.local/api/documents").mock(
        return_value=httpx.Response(200, json={"documents": [{"id": "d1"}], "total": 1})
    )
    respx.get("http://cms.local/api/documents/d1").mock(
        return_value=httpx.Response(
            200,
            json={
                "id": "d1",
                "doc_type": "blog_post",
                "slug": "hello",
                "published": True,
                "has_draft": False,
                "draft_version": 3,
                "body": {
                    "image": {
                        "src": "https://cms.joellithgow.com/media/iiif/originals/a/x.webp/full/1200,/0/default.webp",
                        "alt": "X",
                    }
                },
            },
        )
    )
    iiif_route = respx.get(
        "http://cms.local/media/iiif/originals/a/x.webp/full/1200,/0/default.webp"
    ).mock(
        return_value=httpx.Response(
            302,
            headers={
                "location": "https://media.joellithgow.com/derivatives/originals/a/x.webp/full/1200,/0/default.webp"
            },
        )
    )
    patch_route = respx.patch("http://cms.local/api/documents/d1").mock(
        return_value=httpx.Response(200, json={"id": "d1"})
    )
    pub_route = respx.post("http://cms.local/api/documents/d1/publish").mock(
        return_value=httpx.Response(200, json={"id": "d1", "published": True})
    )

    with httpx.Client(base_url="http://cms.local") as client:
        changes = migrate_documents(client, media_api_key="mkey", apply=True)

    assert len(changes) == 1
    assert iiif_route.called
    assert iiif_route.calls.last.request.headers["Authorization"] == "Bearer mkey"
    assert patch_route.called
    assert pub_route.called
