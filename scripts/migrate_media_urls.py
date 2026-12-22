"""
Rewrite legacy ``https://cms.joellithgow.com/media/iiif/...`` URLs in CMS
documents to direct ``https://media.joellithgow.com/derivatives/...`` URLs.

Dry-run by default: lists every document and URL that would change without
writing anything. Pass ``--apply`` to ensure each rendition exists in the
public derivatives bucket (via an authenticated GET to the media ``/iiif``
route) and PATCH + publish updated documents.

Usage::

    uv run python scripts/migrate_media_urls.py \\
        --cms-url https://cms.joellithgow.com \\
        --api-key "$CMS_API_KEY"

    uv run python scripts/migrate_media_urls.py \\
        --cms-url https://cms.joellithgow.com \\
        --api-key "$CMS_API_KEY" \\
        --media-api-key "$MEDIA_API_KEY" \\
        --apply
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from typing import Any

import httpx

DEFAULT_PUBLIC_MEDIA_URL = "https://media.joellithgow.com"

# Matches https://cms.joellithgow.com/media/iiif/<key>/<region>/<size>/<rot>/<qual>.<ext>
# (or any CMS host with /media/iiif/...). Stops at whitespace or quotes so inline
# Markdown/HTML strings rewrite cleanly too.
IIIF_URL_RE = re.compile(
    r"https?://[^/\s\"'()]+/media/iiif/"
    r"(?P<suffix>.+?/(?:full|square|\d+,\d+,\d+,\d+)/[^/\s\"'()]+/\d+/\w+\.\w+)"
)


def rewrite_url(text: str, public_media_url: str = DEFAULT_PUBLIC_MEDIA_URL) -> tuple[str, list[str]]:
    """Replace legacy ``/media/iiif/...`` URLs in *text* with direct public URLs.

    Returns ``(new_text, matched_suffixes)``.
    """
    base = public_media_url.rstrip("/")
    suffixes: list[str] = []

    def _sub(match: re.Match[str]) -> str:
        suffix = match.group("suffix")
        suffixes.append(suffix)
        return f"{base}/derivatives/{suffix}"

    return IIIF_URL_RE.sub(_sub, text), suffixes


def rewrite_value(
    value: Any, public_media_url: str = DEFAULT_PUBLIC_MEDIA_URL
) -> tuple[Any, list[str]]:
    """Recursively rewrite legacy media URLs in any JSON-like structure."""
    if isinstance(value, str):
        return rewrite_url(value, public_media_url)
    if isinstance(value, list):
        out_list = []
        suffixes: list[str] = []
        for item in value:
            new_item, found = rewrite_value(item, public_media_url)
            out_list.append(new_item)
            suffixes.extend(found)
        return out_list, suffixes
    if isinstance(value, dict):
        out_dict = {}
        suffixes = []
        for k, v in value.items():
            new_v, found = rewrite_value(v, public_media_url)
            out_dict[k] = new_v
            suffixes.extend(found)
        return out_dict, suffixes
    return value, []


def _get_with_retry(
    client: httpx.Client, url: str, *, params: dict[str, Any] | None = None
) -> httpx.Response:
    """Retry once on stale HTTP/1.1 keep-alive resets."""
    for attempt in range(2):
        try:
            res = client.get(url, params=params)
            res.raise_for_status()
            return res
        except (httpx.ReadError, httpx.RemoteProtocolError):
            if attempt == 1:
                raise
    raise AssertionError("unreachable")


def list_all_documents(client: httpx.Client) -> list[dict[str, Any]]:
    """Fetch every document (published and draft) from the CMS."""
    docs: list[dict[str, Any]] = []
    offset = 0
    limit = 100
    while True:
        res = _get_with_retry(client, "/api/documents", params={"limit": limit, "offset": offset})
        data = res.json()
        page = data.get("documents", [])
        docs.extend(page)
        total = data.get("total", len(docs))
        if len(docs) >= total or len(page) < limit:
            break
        offset += limit
    return docs


def ensure_rendition_exists(
    client: httpx.Client,
    suffix: str,
    *,
    media_api_key: str | None = None,
) -> str:
    """Hit ``/media/iiif/{suffix}`` with auth so the derivative is rendered in R2."""
    headers = {"Authorization": f"Bearer {media_api_key}"} if media_api_key else {}
    res = client.get(f"/media/iiif/{suffix}", headers=headers, follow_redirects=False)
    if res.status_code != 302:
        raise RuntimeError(
            f"Expected 302 rendering /media/iiif/{suffix}, got {res.status_code}: {res.text[:200]}"
        )
    return res.headers["location"]


def migrate_documents(
    client: httpx.Client,
    *,
    public_media_url: str = DEFAULT_PUBLIC_MEDIA_URL,
    media_api_key: str | None = None,
    apply: bool = False,
) -> list[dict[str, Any]]:
    """Scan all documents and rewrite legacy IIIF URLs.

    Returns a list of change records ``{id, doc_type, slug, urls_rewritten, published}``.
    """
    changes: list[dict[str, Any]] = []
    rendered: set[str] = set()

    for doc in list_all_documents(client):
        doc_id = doc["id"]
        # Skip per-document fetches when the list payload has no legacy URLs and
        # no separate draft copy (avoids hundreds of round trips on gateway data).
        if "body" in doc:
            _, list_suffixes = rewrite_value(doc.get("body") or {}, public_media_url)
            if not list_suffixes and not doc.get("has_draft"):
                continue

        # Read draft copy if present so we do not lose unpublished work.
        detail_res = _get_with_retry(client, f"/api/documents/{doc_id}", params={"draft": "true"})
        detail = detail_res.json()

        body = detail.get("body") or {}
        new_body, suffixes = rewrite_value(body, public_media_url)
        if not suffixes:
            continue

        changes.append(
            {
                "id": doc_id,
                "doc_type": detail.get("doc_type"),
                "slug": detail.get("slug"),
                "urls_rewritten": len(suffixes),
                "suffixes": suffixes,
                "published": bool(detail.get("published")),
            }
        )

        if not apply:
            continue

        for suffix in suffixes:
            if suffix not in rendered:
                ensure_rendition_exists(client, suffix, media_api_key=media_api_key)
                rendered.add(suffix)

        patch_payload: dict[str, Any] = {"body": new_body}
        if detail.get("draft_version") is not None:
            patch_payload["base_version"] = detail["draft_version"]

        patch_res = client.patch(f"/api/documents/{doc_id}", json=patch_payload)
        patch_res.raise_for_status()

        # Re-publish documents that were already live and had no other unpublished draft.
        if detail.get("published") and not detail.get("has_draft"):
            pub_res = client.post(f"/api/documents/{doc_id}/publish")
            pub_res.raise_for_status()

    return changes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Migrate legacy /media/iiif URLs to direct R2 URLs")
    parser.add_argument(
        "--cms-url",
        default=os.environ.get("ASTRAEUS_URL", "http://localhost:8001"),
        help="Base CMS URL",
    )
    parser.add_argument(
        "--api-key",
        default=os.environ.get("CMS_API_KEY") or os.environ.get("ASTRAEUS_API_KEY"),
        help="CMS API key",
    )
    parser.add_argument(
        "--media-api-key",
        default=os.environ.get("MEDIA_API_KEY"),
        help="Media API key for triggering pre-renders (defaults to --api-key)",
    )
    parser.add_argument(
        "--public-media-url",
        default=os.environ.get("MEDIA_DERIVATIVES_PUBLIC_URL", DEFAULT_PUBLIC_MEDIA_URL),
        help="Target public derivatives base URL",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Apply changes (without this flag, runs as a dry run)",
    )
    args = parser.parse_args(argv)

    headers = {"Authorization": f"Bearer {args.api_key}"} if args.api_key else {}
    with httpx.Client(base_url=args.cms_url.rstrip("/"), headers=headers, timeout=60.0) as client:
        changes = migrate_documents(
            client,
            public_media_url=args.public_media_url,
            media_api_key=args.media_api_key or args.api_key,
            apply=args.apply,
        )

    mode = "APPLIED" if args.apply else "DRY RUN"
    print(f"[{mode}] {len(changes)} document(s) with legacy /media/iiif URLs:")
    for c in changes:
        print(f"  - {c['doc_type']}/{c['slug']} ({c['id']}): {c['urls_rewritten']} URL(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
