#!/usr/bin/env python3
"""Rank free-tier LLMs by intelligence-per-dollar (Artificial Analysis API v2),
with OpenRouter pricing appended and opencode-go availability flagged.

Pulls all pages of the /language/models/free endpoint, keeps models released
in the last 6 months, then ranks them by "bang for the buck" using OpenRouter
pricing where available (AA pricing as fallback).
Cost is a BLENDED price per 1M tokens: 0.75*input + 0.25*output,
the standard 3:1 input:output token mix of typical chat workloads.
"""

import json
import re
import subprocess
import urllib.request
from datetime import date, timedelta

from tabulate import tabulate

AA_URL = "https://artificialanalysis.ai/api/v2/language/models/free"
OR_URL = "https://openrouter.ai/api/v1/models"
CUTOFF = date.today() - timedelta(days=182)  # ~6 months
IN_WEIGHT, OUT_WEIGHT = 0.75, 0.25  # 3:1 input:output token mix
TOP_SMART = 20
TOP_VALUE = 20
MAX_MODEL_WIDTH = 40  # wrap model names longer than this instead of letting them widen the table


def load_api_key(path=".env"):
    for line in open(path):
        line = line.strip()
        if line.startswith("ARTIFICIAL_ANALYSIS_API_KEY="):
            key = line.split("=", 1)[1].strip().strip("'\"")
            if key:
                return key
    raise SystemExit(f"Put ARTIFICIAL_ANALYSIS_API_KEY=<key> in {path}")


def fetch_json(url, headers=None):
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req) as resp:
        return json.load(resp)


def fetch_models():
    models, page = [], 1
    while True:
        body = fetch_json(f"{AA_URL}?page={page}", {"x-api-key": load_api_key()})
        models += body["data"]
        if not body["pagination"]["has_more"]:
            return models
        page += 1


# --- Fuzzy model matching (shared by OpenRouter + opencode-go) -------------

DATE_SUFFIX = re.compile(r"(20\d{6}|\d{4})$")  # -20260420 / -0309 style stamps
QUALIFIERS = ("nonreasoning", "reasoning", "nonthinking", "thinking")


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def strip_date_stamps(s):
    while True:
        stripped = DATE_SUFFIX.sub("", s).rstrip("-")
        if stripped == s or not stripped:
            return stripped
        s = stripped


def aa_keys(aa_model):
    """Normalized lookup keys for an AA model, best candidate first."""
    slug = aa_model["slug"]
    keys = [norm(slug)]
    no_dates = norm(strip_date_stamps(slug))
    if no_dates != keys[0]:
        keys.append(no_dates)
    name_base = re.sub(r"\(.*?\)", "", aa_model["name"])
    keys.append(norm(name_base))
    quals = re.findall(r"\((.*?)\)", aa_model["name"])
    if quals:
        keys.append(norm(name_base + "".join(quals)))
    return keys


def match_model(aa_model, idx):
    """Best-effort match of an AA model against a {normalized key: value} index."""
    for k in aa_keys(aa_model):
        if k and k in idx:
            return idx[k]
        for q in QUALIFIERS:
            if k.endswith(q) and k[: -len(q)] in idx:
                return idx[k[: -len(q)]]
    return None


def build_or_index(or_models):
    """Map normalized key -> OpenRouter model, preferring the plain variant
    over ':free' over ':batch'."""
    idx = {}
    for m in or_models:
        mid = m["id"].lstrip("~")
        base, _, variant = mid.rpartition(":")
        key = norm((base if base else variant).split("/", 1)[-1])
        rank = 0 if ":" not in mid else (1 if variant == "free" else 2)
        if key not in idx or rank < idx[key][0]:
            idx[key] = (rank, m)
    return {k: v[1] for k, v in idx.items()}


def fetch_opencode_go_models():
    """Model ids available via the opencode-go provider, as {norm key: id}."""
    try:
        out = subprocess.run(
            ["opencode", "models"], capture_output=True, text=True,
            timeout=30, check=True,
        ).stdout
    except (OSError, subprocess.SubprocessError) as e:
        print(f"warning: could not run `opencode models` ({e}); continuing without it\n")
        return {}
    return {
        norm(line.strip().split("/", 1)[1]): line.strip()
        for line in out.splitlines()
        if line.strip().startswith("opencode-go/")
    }


def or_blended_price(or_model):
    """Blended $/1M from an OpenRouter model, or None if unavailable."""
    if not or_model:
        return None
    pricing = or_model.get("pricing") or {}
    try:
        pin, pout = float(pricing["prompt"]), float(pricing["completion"])
    except (KeyError, TypeError, ValueError):
        return None
    if pin < 0 or pout < 0:  # -1 marks unpriced pseudo-models
        return None
    return IN_WEIGHT * pin * 1e6 + OUT_WEIGHT * pout * 1e6


def main():
    try:
        or_idx = build_or_index(fetch_json(OR_URL)["data"])
    except Exception as e:
        print(f"warning: OpenRouter fetch failed ({e}); continuing without it\n")
        or_idx = {}
    oc_idx = fetch_opencode_go_models()

    rows = []
    for m in fetch_models():
        ii = m["evaluations"]["artificial_analysis_intelligence_index"]
        pricing = m.get("pricing") or {}
        in_price = pricing.get("price_1m_input_tokens")
        out_price = pricing.get("price_1m_output_tokens")
        released = m.get("release_date")
        if ii is None or in_price is None or out_price is None or not released:
            continue
        released = date.fromisoformat(released)
        if released < CUTOFF:
            continue
        blended = IN_WEIGHT * in_price + OUT_WEIGHT * out_price  # $/1M tokens
        if blended <= 0:
            continue
        or_blended = or_blended_price(match_model(m, or_idx))
        # Rank price: OpenRouter when available (and nonzero), else AA.
        rank_price = or_blended if or_blended else blended
        rows.append(
            {
                "name": m["name"],
                "creator": m["model_creator"]["name"],
                "released": released,
                "ii": ii,
                "blended": blended,
                "or_blended": or_blended,
                "value": ii / rank_price,
                "oc": "✓" if match_model(m, oc_idx) else "",
            }
        )

    print(f"{len(rows)} models released since {CUTOFF}")
    print(f"Blended $/1M = {IN_WEIGHT}*input + {OUT_WEIGHT}*output (3:1 token mix)")
    print(f"Value = intelligence index / OpenRouter blended $/1M")
    print(f"        (AA blended fallback for models not on OpenRouter; '-' = not listed)")
    print(f"OC = available on opencode go\n")

    by_ii = sorted(rows, key=lambda r: r["ii"], reverse=True)

    print(f"== Top {TOP_SMART} by Intelligence Index ==")
    print(
        tabulate(
            [
                [i, r["name"], r["creator"], r["oc"], r["ii"], r["blended"], r["or_blended"]]
                for i, r in enumerate(by_ii[:TOP_SMART], 1)
            ],
            headers=["#", "Model", "Creator", "OC", "II", "AA Bl $/1M", "OR Bl $/1M"],
            floatfmt=["", "", "", "", ".1f", ".3f", ".3f"],
            maxcolwidths=[None, MAX_MODEL_WIDTH, None, None, None, None, None],
        )
    )

    # Value floor: must at least match the II of the #20 smartest model.
    floor = by_ii[min(TOP_SMART, len(by_ii)) - 1]["ii"] if by_ii else 0
    eligible = [r for r in rows if r["ii"] >= floor]

    print(f"\n== Bang for the Buck - Top {TOP_VALUE} (II floor: {floor:.1f}) ==")
    print(
        tabulate(
            [
                [i, r["name"], r["creator"], r["oc"], r["ii"], r["blended"], r["or_blended"],
                 r["value"], r["released"]]
                for i, r in enumerate(
                    sorted(eligible, key=lambda r: r["value"], reverse=True)[:TOP_VALUE], 1
                )
            ],
            headers=["#", "Model", "Creator", "OC", "II", "AA Bl $/1M", "OR Bl $/1M",
                     "Value", "Released"],
            floatfmt=["", "", "", "", ".1f", ".3f", ".3f", ".1f", ""],
            maxcolwidths=[None, MAX_MODEL_WIDTH, None, None, None, None, None, None, None],
        )
    )


if __name__ == "__main__":
    main()
