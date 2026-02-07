#!/usr/bin/env python3
"""Launch all kodosumi flows simultaneously with default test inputs."""

import argparse
import asyncio
import json
import sys
from pathlib import Path
from urllib.parse import urlparse

import httpx

CHUNK_SIZE = 1024 * 1024  # 1 MB

# Default test inputs keyed by route prefix (extracted from base_url).
# Flows with "files" require --image to be provided; otherwise they are skipped.
TEST_INPUTS = {
    "/meme-creator": {
        "inputs": {"text": "When all your flows deploy on the first try"},
    },
    "/midesk-agent": {
        "inputs": {"question": "What are the latest trends in AI?"},
    },
    "/mass-image-generator": {
        "inputs": {"prompt": "A futuristic cityscape at sunset"},
    },
    "/llm-txt-generator": {
        "inputs": {
            "urls": "https://example.com",
            "max_urls": "5",
            "show_full_text": True,
        },
    },
    "/External-Attention-Insights-Agent": {
        "inputs": {
            "input_url": "https://example.com",
            "study_type": "web",
            "content_type": "business",
        },
    },
    "/media-trend-agent": {
        "inputs": {
            "keywords": "artificial intelligence",
            "sources": "TechCrunch",
            "analysis_days": "7",
        },
    },
    "/movie-production-agent": {
        "inputs": {
            "movie_idea": "A developer discovers their code can predict the future",
            "genre": "Sci-Fi",
            "target_audience": "General",
            "estimated_runtime": "90",
        },
    },
    # File-upload flows
    "/mockup": {
        "inputs": {},
        "files": {"field": "screenshot", "count": 1},
    },
    "/ad-anim": {
        "inputs": {},
        "files": {"field": "images", "count": 2},
    },
    "/mass-video": {
        "inputs": {"prompt": "Gentle camera pan across the scene"},
        "files": {"field": "image", "count": 1},
    },
}


async def authenticate(
    client: httpx.AsyncClient, base_url: str, username: str, password: str
) -> str:
    """Authenticate and return JWT token."""
    resp = await client.post(
        f"{base_url}/api/login",
        json={"name": username, "password": password},
    )
    resp.raise_for_status()
    return resp.json()["KODOSUMI_API_KEY"]


async def discover_flows(
    client: httpx.AsyncClient, base_url: str, token: str
) -> list[dict]:
    """Query the koco server for registered flows and their proxy URLs."""
    flows = []
    offset = None
    while True:
        url = f"{base_url}/flow/?pp=50"
        if offset:
            url += f"&offset={offset}"
        resp = await client.get(url, headers={"KODOSUMI_API_KEY": token})
        resp.raise_for_status()
        data = resp.json()
        for item in data.get("items", []):
            parsed = urlparse(item["base_url"])
            route = parsed.path.rstrip("/")
            flows.append({
                "summary": item.get("summary", route),
                "route": route,
                "proxy_url": item["url"],
                "method": item.get("method", "GET"),
            })
        offset = data.get("offset")
        if not offset:
            break
    return flows


async def upload_files(
    client: httpx.AsyncClient,
    base_url: str,
    token: str,
    image_path: str,
    count: int,
) -> tuple[str, dict]:
    """Upload an image file `count` times and return (batch_id, items_dict)."""
    headers = {"KODOSUMI_API_KEY": token}
    file_data = Path(image_path).read_bytes()
    filename = Path(image_path).name
    total_chunks = max(1, (len(file_data) + CHUNK_SIZE - 1) // CHUNK_SIZE)

    # Init batch
    resp = await client.post(f"{base_url}/files/init_batch", headers=headers)
    resp.raise_for_status()
    batch_id = resp.json()["batch_id"]

    items = {}
    for n in range(count):
        # Use distinct filenames when uploading multiple copies
        upload_name = filename if count == 1 else f"{Path(filename).stem}_{n+1}{Path(filename).suffix}"

        # Init upload
        resp = await client.post(
            f"{base_url}/files/init",
            json={
                "filename": upload_name,
                "total_chunks": total_chunks,
                "batch_id": batch_id,
            },
            headers=headers,
        )
        resp.raise_for_status()
        upload_id = resp.json()["upload_id"]

        # Upload chunks
        for i in range(total_chunks):
            chunk = file_data[i * CHUNK_SIZE : (i + 1) * CHUNK_SIZE]
            resp = await client.post(
                f"{base_url}/files/chunk",
                data={"upload_id": upload_id, "chunk_number": str(i)},
                files={"chunk": (f"chunk_{i}", chunk, "application/octet-stream")},
                headers=headers,
            )
            resp.raise_for_status()

        items[upload_id] = {"filename": upload_name, "totalChunks": total_chunks}

    return batch_id, items


async def launch_flow(
    client: httpx.AsyncClient,
    base_url: str,
    token: str,
    summary: str,
    proxy_url: str,
    inputs: dict,
    file_cfg: dict | None = None,
    image_path: str | None = None,
) -> dict:
    """Launch a single flow via the koco proxy and return result."""
    payload = dict(inputs)

    if file_cfg and image_path:
        batch_id, items = await upload_files(
            client, base_url, token, image_path, file_cfg["count"]
        )
        payload[file_cfg["field"]] = json.dumps({
            "batchId": batch_id,
            "items": items,
        })

    resp = await client.post(
        f"{base_url}{proxy_url}",
        json=payload,
        headers={"KODOSUMI_API_KEY": token},
    )
    resp.raise_for_status()
    data = resp.json()
    fid = data.get("result") or data.get("fid")
    return {"flow": summary, "status": "ok", "fid": fid}


async def run(args: argparse.Namespace) -> int:
    """Main async entry point."""
    base_url = args.server.rstrip("/")
    image_path = args.image

    async with httpx.AsyncClient(
        timeout=args.timeout, follow_redirects=False
    ) as client:
        # Authenticate
        if not args.json:
            print(f"Authenticating as {args.username} on {base_url} ...")
        try:
            token = await authenticate(
                client, base_url, args.username, args.password
            )
        except httpx.HTTPStatusError as e:
            print(
                f"Authentication failed: HTTP {e.response.status_code}",
                file=sys.stderr,
            )
            return 1
        except httpx.ConnectError:
            print(f"Cannot connect to {base_url}", file=sys.stderr)
            return 1

        # Discover registered flows
        if not args.json:
            print("Discovering flows ...")
        registered = await discover_flows(client, base_url, token)

        # Match flows to test inputs, deduplicate
        launchable = []
        skipped = []
        unknown = []
        seen_routes = set()
        for flow in registered:
            route = flow["route"]
            if route in seen_routes:
                continue
            seen_routes.add(route)

            cfg = TEST_INPUTS.get(route)
            if cfg is None:
                unknown.append(flow)
                continue
            file_cfg = cfg.get("files")
            if file_cfg and not image_path:
                skipped.append({
                    "flow": flow["summary"],
                    "reason": "Requires --image",
                })
                continue
            launchable.append({
                **flow,
                "inputs": cfg.get("inputs", {}),
                "file_cfg": file_cfg,
            })

        # Apply --only / --exclude filters
        if args.only:
            launchable = [
                f for f in launchable
                if any(
                    o.lower() in f["summary"].lower()
                    or o.lower() in f["route"].lower()
                    for o in args.only
                )
            ]
        if args.exclude:
            launchable = [
                f for f in launchable
                if not any(
                    e.lower() in f["summary"].lower()
                    or e.lower() in f["route"].lower()
                    for e in args.exclude
                )
            ]

        if not launchable:
            print("No flows to launch.")
            return 1

        if not args.json:
            print(f"Launching {len(launchable)} flows ...\n")

        # Launch all flows concurrently
        tasks = [
            launch_flow(
                client,
                base_url,
                token,
                f["summary"],
                f["proxy_url"],
                f["inputs"],
                file_cfg=f.get("file_cfg"),
                image_path=image_path,
            )
            for f in launchable
        ]
        raw_results = await asyncio.gather(*tasks, return_exceptions=True)

    # Process results
    results = []
    for flow, raw in zip(launchable, raw_results):
        if isinstance(raw, Exception):
            detail = str(raw)
            if isinstance(raw, httpx.HTTPStatusError):
                detail = f"HTTP {raw.response.status_code}: {raw.response.text[:200]}"
            results.append({
                "flow": flow["summary"],
                "status": "error",
                "error": detail,
            })
        else:
            results.append(raw)

    # Output
    if args.json:
        ok = [r for r in results if r["status"] == "ok"]
        err = [r for r in results if r["status"] == "error"]
        print(json.dumps({
            "launched": len(ok),
            "failed": len(err),
            "skipped": len(skipped),
            "results": results,
            "skipped_flows": skipped,
            "unknown_flows": [
                {"flow": u["summary"], "route": u["route"]} for u in unknown
            ],
        }, indent=2))
    else:
        name_width = max((len(r["flow"]) for r in results), default=20)
        for r in results:
            if r["status"] == "ok":
                print(f"  ok    {r['flow']:<{name_width}}  fid: {r['fid']}")
            else:
                print(f"  FAIL  {r['flow']:<{name_width}}  {r['error']}")

        ok_count = sum(1 for r in results if r["status"] == "ok")
        fail_count = len(results) - ok_count
        print(f"\nLaunched: {ok_count}  Failed: {fail_count}  "
              f"Skipped: {len(skipped)}")

        if skipped and not args.only:
            print("\nSkipped flows (pass --image to include):")
            for s in skipped:
                print(f"  - {s['flow']}")

        if unknown:
            print("\nUnknown flows (no test inputs defined):")
            for u in unknown:
                print(f"  - {u['summary']} ({u['route']})")

    return 0 if all(r["status"] == "ok" for r in results) else 1


def main():
    parser = argparse.ArgumentParser(
        description="Launch all kodosumi flows with default test inputs."
    )
    parser.add_argument(
        "--server", default="http://localhost:3370",
        help="Koco server URL (default: http://localhost:3370)",
    )
    parser.add_argument("--username", default="admin", help="Login username")
    parser.add_argument("--password", required=True, help="Login password")
    parser.add_argument(
        "--image", metavar="PATH",
        help="Path to a test image for file-upload flows",
    )
    parser.add_argument(
        "--only", nargs="+", metavar="FLOW",
        help="Launch only flows matching these names/routes (substring match)",
    )
    parser.add_argument(
        "--exclude", nargs="+", metavar="FLOW",
        help="Exclude flows matching these names/routes (substring match)",
    )
    parser.add_argument(
        "--json", action="store_true",
        help="Output results as JSON",
    )
    parser.add_argument(
        "--timeout", type=float, default=120,
        help="HTTP request timeout in seconds (default: 120)",
    )
    parser.add_argument(
        "--list", action="store_true", dest="list_flows",
        help="List discovered flows and exit (requires auth)",
    )
    args = parser.parse_args()

    if args.image and not Path(args.image).is_file():
        print(f"Image file not found: {args.image}", file=sys.stderr)
        sys.exit(1)

    if args.list_flows:
        async def _list():
            async with httpx.AsyncClient(timeout=args.timeout) as client:
                base_url = args.server.rstrip("/")
                token = await authenticate(
                    client, base_url, args.username, args.password
                )
                flows = await discover_flows(client, base_url, token)
                seen = set()
                for f in flows:
                    if f["route"] in seen:
                        continue
                    seen.add(f["route"])
                    cfg = TEST_INPUTS.get(f["route"])
                    if cfg and "files" in cfg:
                        tag = "  [needs --image]" if not args.image else ""
                    elif cfg:
                        tag = ""
                    else:
                        tag = "  [no test inputs]"
                    print(f"  {f['summary']:<40} {f['route']}{tag}")
        try:
            asyncio.run(_list())
        except httpx.HTTPStatusError as e:
            print(
                f"Authentication failed: HTTP {e.response.status_code}",
                file=sys.stderr,
            )
            sys.exit(1)
        except httpx.ConnectError:
            print(f"Cannot connect to {args.server}", file=sys.stderr)
            sys.exit(1)
        return

    sys.exit(asyncio.run(run(args)))


if __name__ == "__main__":
    main()
