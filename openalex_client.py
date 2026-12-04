"""Minimal OpenAlex client: API key from .env, on-disk cache, retries, cursor paging."""
import hashlib
import json
import os
import time
from pathlib import Path

import requests

API = "https://api.openalex.org"
ROOT = Path(__file__).resolve().parent
CACHE_DIR = ROOT / "cache"


def _load_api_key():
    key = os.environ.get("OPENALEX_API_KEY")
    if key:
        return key
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            if line.startswith("OPENALEX_API_KEY="):
                return line.split("=", 1)[1].strip()
    raise SystemExit("OPENALEX_API_KEY manquante (variable d'environnement ou fichier .env)")


API_KEY = _load_api_key()
SESSION = requests.Session()


def get(endpoint, params, use_cache=True):
    """GET {API}/{endpoint} with params; responses cached on disk (key excluded from cache id)."""
    cache_id = hashlib.sha1(
        (endpoint + "?" + "&".join(f"{k}={params[k]}" for k in sorted(params))).encode()
    ).hexdigest()
    cache_file = CACHE_DIR / f"{cache_id}.json"
    if use_cache and cache_file.exists():
        return json.loads(cache_file.read_text())
    full = dict(params, api_key=API_KEY)
    for attempt in range(8):
        try:
            r = SESSION.get(f"{API}/{endpoint}", params=full, timeout=120)
        except requests.RequestException:
            time.sleep(2 ** attempt)
            continue
        if r.status_code == 200:
            data = r.json()
            CACHE_DIR.mkdir(exist_ok=True)
            cache_file.write_text(json.dumps(data))
            return data
        if r.status_code in (429, 500, 502, 503, 504):
            time.sleep(min(60, 2 ** attempt))
            continue
        raise RuntimeError(f"HTTP {r.status_code} on {endpoint} {params}: {r.text[:500]}")
    raise RuntimeError(f"Échec après retries: {endpoint} {params}")


def group_by_all(filter_str, group_by="primary_location.source.id"):
    """All groups (not only the first 200) of a works group_by, via cursor paging."""
    out = {}
    cursor = "*"
    while cursor:
        d = get("works", {"filter": filter_str, "group_by": group_by,
                          "per_page": 200, "cursor": cursor})
        for g in d["group_by"]:
            out[g["key"]] = g["count"]
        cursor = d["meta"].get("next_cursor")
        if not d["group_by"]:
            break
    return out
