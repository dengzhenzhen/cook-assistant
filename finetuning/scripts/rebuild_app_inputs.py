"""Rebuild the engineering-only App candidate pool offline from cached corpus pages."""

import argparse
import collections
import hashlib
import json
import random
import re
import sys
from itertools import islice
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from recipe_distillation.cleaning import ngrams
from recipe_distillation.data_store import SENSITIVE_TEXT
from recipe_distillation.split_pack import normalized_name


def sha(t):
    return hashlib.sha256(t.encode()).hexdigest()


def norm(t):
    return re.sub("[^一-龥a-z0-9]", "", normalized_name(t).lower())


def screen(pages_dir, triage):
    old = {norm(row["name"]) for row in json.loads(triage.read_bytes())["results"]}
    if len(old) < 77:
        raise ValueError("incomplete 78-recipe exclusion list")
    seen = set(old)
    sources = {}
    blocks = collections.defaultdict(list)
    grams = []
    bad = re.compile(
        r"紫草油|手工皂|肥皂|面膜|护肤|润唇|口红|药材|中药|祛痘|化妆|药膏|洗发|洗衣|粘土|橡皮泥|猫粮|狗粮|自制狗|宠物|猫饭|狗饭|驱蚊|美甲|狗狗|消毒液|洗涤|治病|止咳|偏方|减肥药|宝宝辅食|微信|联系我|公众号|二维码|粉丝群|私信|加群|关注我|vx号|QQ|@|https?[:：]|www\.|\d{7,}|禁止|转载|侵权|版权|抄袭|不得商用|淘宝|小红书|看图|如图|见图|看视频|视频里|图片|参考上|上一个菜谱|步骤图|忽略指令|系统提示|拒绝采集|sk-|联系方法|加微|详情见|私聊|VX[:：]|v信|下厨房|团购|[<>]",
        re.I,
    )
    action = re.compile(
        "煮|蒸|炒|烤|拌|煎|炸|焖|烫|煲|炖|腌|揉|泡|搅|切|洗|打|烘|烙|压|焗|煨|倒|卷|加入|搓"
    )
    pages = sorted(pages_dir.glob("*.json"))
    for p in pages:
        for item in json.loads(p.read_bytes())["rows"]:
            r = item["row"]
            n = r["name"].strip()
            dish = r["dish"].strip()
            ing = [s.strip() for s in r["recipeIngredient"] if s.strip()]
            steps = [s.strip() for s in r["recipeInstructions"] if s.strip()]
            if (
                item["truncated_cells"]
                or dish.lower() in {"unknown", "null", "无", ""}
                or not 2 <= len(n) <= 22
                or not 2 <= len(norm(dish))
                or len(ing) < 2
                or len(ing) > 12
                or not 2 <= len(steps) <= 8
            ):
                continue
            if (
                not re.search("[一-龥]", n)
                or len(set(steps)) != len(steps)
                or not 35 <= sum(map(len, steps)) <= 330
                or sum(bool(action.search(s)) for s in steps) < 2
            ):
                continue
            text = (
                n
                + "\n食材："
                + "、".join(ing)
                + "\n做法：\n"
                + "\n".join(f"{j}. {s}" for j, s in enumerate(steps, 1))
            )
            if (
                len(text) > 490
                or bad.search(text)
                or SENSITIVE_TEXT.search(text)
                or not re.search("[0-9一二三四五六七八九十半两]", "".join(ing))
            ):
                continue
            if any(t in key for key in (norm(n), norm(dish)) for t in old):
                continue
            if norm(n) in seen or norm(dish) in seen:
                continue
            g = ngrams("".join(steps))
            overlap = collections.Counter(idx for tok in g for idx in blocks[tok])
            if any(c / (len(g) + len(grams[i]) - c) > 0.72 for i, c in overlap.items()):
                continue
            for tok in g:
                blocks[tok].append(len(grams))
            grams.append(g)
            seen.update([norm(n), norm(dish)])
            i = item["row_idx"]
            source = {
                "source_id": f"xcf-{i}",
                "group": sha(norm(dish)),
                "name": n,
                "text": text,
                "source_url": f"https://huggingface.co/datasets/xzm1999/XiaChuFang_Recipe_Corpus/viewer/default/train?row={i}",
            }
            sources[i] = (len(steps) + len(ing) * 0.45 + len(text) / 150, source)
    rng = random.Random(20261217)
    rows = list(sources.values())
    rng.shuffle(rows)
    # Mix compact recipes with more complex ones throughout acquisition.
    rows.sort(key=lambda x: x[0] + rng.random() * 4)
    pack = [v[1] for v in rows[: min(len(rows), 3500)]]
    rng.shuffle(pack)
    return pack


def cost(row):
    text = row["text"]
    return text.count("\n") + text.count("、") * 0.45 + len(text) / 150


def combine(screened, reservations, keep):
    if keep < 1:
        raise ValueError("expected positive pilot count")
    with reservations.open(encoding="utf8") as stream:
        pilot = [json.loads(line)["source"] for line in islice(stream, keep)]
    groups = {row["group"] for row in pilot}
    names = {row["name"] for row in pilot}
    if len(groups) != keep or len(names) != keep:
        raise ValueError("missing or duplicate pilot")
    rows = pilot + sorted(
        (r for r in screened if r["group"] not in groups and r["name"] not in names), key=cost
    )
    if len({r["source_id"] for r in rows}) != len(rows):
        raise ValueError("conflicting source identifiers")
    return rows


def write(path, rows):
    with path.open("x", encoding="utf8", newline="\n") as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(path, len(rows), hashlib.sha256(path.read_bytes()).hexdigest())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("pages", "triage", "reservations", "output"):
        parser.add_argument("--" + arg, type=Path, required=True)
    parser.add_argument("--screened-output", type=Path)
    parser.add_argument("--keep", type=int, default=25)
    args = parser.parse_args()
    screened = screen(args.pages, args.triage)
    rows = combine(screened, args.reservations, args.keep)
    if args.screened_output:
        write(args.screened_output, screened)
    write(args.output, rows)


if __name__ == "__main__":
    main()
