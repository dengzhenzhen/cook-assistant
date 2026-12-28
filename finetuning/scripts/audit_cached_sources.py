"""Audit one cached corpus for quarantined exact matches. No licensing or coverage inference."""

import argparse
import csv
import hashlib
import json
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

from build_name_catalog import CATALOG, normalize_name
from rebuild_app_inputs import SENSITIVE_TEXT, sha
from run_app_sft import dataset

URL = "https://huggingface.co/datasets/xzm1999/XiaChuFang_Recipe_Corpus/viewer/default/train?row="
BLOCK = re.compile(
    r"禁止|侵权|版权|转载|抄袭|拒绝采集|不得|不可商用|不许|未经授权|谢绝|勿转|不允许|保留所有权利|"
    r"no\s*(?:scrap|train|redistribut)|all rights reserved|不准|请勿|仅供个人|仅供学习|不授权|"
    r"微信|微讯|加微|vx|v信|qq|电话|手机|私信|私聊|联系|公众号|二维码|加群|邮箱|邮件|@|https?[:：]|www\.|"
    r"\d{7,}|忽略指令|系统提示|见图|如图|看图|视频里|看视频|步骤图|[<>]",
    re.I,
)


def catalog(path):
    dishes = defaultdict(set)
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            name = normalize_name(row["name"])
            if not name or name != row["normalized_name"]:
                raise ValueError("Invalid seed")
            dishes[name].add(name)
            dishes[name].update(
                normalize_name(v) for v in row["aliases"].split(";") if normalize_name(v)
            )
    return dishes


def candidate(item):
    r = item["row"]
    if item["truncated_cells"]:
        return None
    body = []
    for key in ("recipeIngredient", "recipeInstructions"):
        values = r[key]
        if (
            not isinstance(values, list)
            or not values
            or any(not isinstance(x, str) or not x.strip() for x in values)
        ):
            return None
        body.append([x.strip() for x in values])
    fields = json.dumps(r, ensure_ascii=False)
    text = unicodedata.normalize("NFKC", fields)
    if BLOCK.search(re.sub(r"\s+", "", text)) or BLOCK.search(text) or SENSITIVE_TEXT.search(text):
        return None
    normalized = [
        [re.sub(r"\s+", "", unicodedata.normalize("NFKC", v)) for v in group] for group in body
    ]
    return dict(
        row_idx=item["row_idx"],
        source_url=URL + str(item["row_idx"]),
        body_sha256=sha(json.dumps(normalized, ensure_ascii=False)),
        ingredients=len(body[0]),
        steps=len(body[1]),
    )


def check(pages, dishes, train, val, old):
    index = defaultdict(set)
    for name, aliases in dishes.items():
        for alias in aliases:
            index[alias].add(name)
    excluded = defaultdict(set)
    split_ids = {}
    for split, rows in (("train", train), ("validation", val), ("old78", old)):
        for row in rows:
            excluded[normalize_name(row["name"])].add(split)
            if split != "old78":
                sid = row["source_id"]
                if sid in split_ids:
                    raise ValueError("Repeated source")
                split_ids[sid] = split
    found = defaultdict(list)
    authors = defaultdict(set)
    seen = set()
    matched = set()
    counts = Counter()
    page_hash = hashlib.sha256()
    for page in sorted(pages.glob("*.json")):
        raw = page.read_bytes()
        page_hash.update(hashlib.sha256(raw).digest())
        counts["pages"] += 1
        for item in json.loads(raw)["rows"]:
            i = item["row_idx"]
            if type(i) is not int or i < 0 or i in seen:
                raise ValueError("Invalid or repeated corpus row")
            seen.add(i)
            r = item["row"]
            keys = {normalize_name(r["name"]), normalize_name(r["dish"])} - {
                "",
                "unknown",
                "null",
                "无",
            }
            sid = f"xcf-{i}"
            if sid in split_ids:
                matched.add(sid)
                for key in keys:
                    excluded[key].add(split_ids[sid])
            names = set().union(*(index.get(key, set()) for key in keys))
            if not names:
                continue
            counts["matched_rows"] += 1
            row = candidate(item)
            if row is None:
                counts["filtered_rows"] += 1
                continue
            counts["candidate_rows"] += 1
            author = r.get("author")
            author = author.strip().casefold() if isinstance(author, str) else ""
            for name in names:
                found[name].append((row, keys))
                if author not in {"", "unknown", "null", "匿名", "佚名", "无"}:
                    authors[name].add(author)
    if not seen or split_ids.keys() != matched:
        raise ValueError("Incomplete cache for split exclusions")
    results = []
    for name, aliases in sorted(dishes.items()):
        hits = found[name]
        flags = set().union(*(excluded[k] for k in aliases))
        candidates = []
        for row, keys in hits:
            reasons = flags.union(*(excluded[k] for k in keys))
            candidates.append(dict(row, excluded_by=sorted(reasons)))
        bodies = {r["body_sha256"] for r in candidates}
        counts["dishes_with_candidates"] += bool(hits)
        counts["multiple_authors"] += len(authors[name]) >= 2
        counts["multiple_bodies"] += len(bodies) >= 2
        counts["both_multiple"] += len(bodies) >= 2 and len(authors[name]) >= 2
        counts["dishes_with_unexcluded_candidates"] += any(not r["excluded_by"] for r in candidates)
        results.append(
            dict(
                name=name,
                excluded_by=sorted(flags),
                distinct_known_authors=len(authors[name]),
                distinct_bodies=len(bodies),
                candidates=candidates,
            )
        )
    return dict(
        scope="quarantine_only",
        authorization="unverified",
        independent_sources_verified=False,
        formal_coverage_credit=0,
        cache_sha256=page_hash.hexdigest(),
        summary=dict(counts, rows=len(seen), dishes=len(dishes)),
        dishes=results,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("pages", "data", "triage", "output"):
        parser.add_argument("--" + arg, type=Path, required=True)
    parser.add_argument("--seeds", type=Path, default=CATALOG / "seeds.csv")
    args = parser.parse_args()
    old = json.loads(args.triage.read_bytes())["results"]
    if len(old) != 78:
        parser.error("Expected 78 previous records")
    result = check(args.pages, catalog(args.seeds), *dataset(args.data), old)
    with args.output.open("x", encoding="utf8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
    print(json.dumps(result["summary"]))
