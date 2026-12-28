"""Build or inspect a versioned T13 reviewed local recipe index."""

import argparse
import json
from pathlib import Path

from recipe_distillation.rag_index import IndexConfig, build_index, load_index, query
from recipe_distillation.split_pack import alias_map


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("build")
    build.add_argument("--database", type=Path, required=True)
    build.add_argument("--t06-manifest", type=Path, required=True)
    build.add_argument("--clean-file", type=Path, required=True)
    build.add_argument("--reviews", type=Path, required=True)
    build.add_argument("--catalog", type=Path, default=Path("finetuning/catalog/seeds.csv"))
    build.add_argument("--gold-dir", type=Path)
    build.add_argument("--query-annotations", type=Path)
    build.add_argument("--config", type=Path, default=Path("finetuning/configs/t13-experiment-v1.json"))
    build.add_argument("--output-root", type=Path, required=True)
    build.add_argument("--version", required=True)
    lookup = commands.add_parser("query")
    lookup.add_argument("--index-dir", type=Path, required=True)
    lookup.add_argument("--catalog", type=Path, default=Path("finetuning/catalog/seeds.csv"))
    lookup.add_argument("--text", required=True)
    args = parser.parse_args()
    try:
        if args.command == "build":
            config = IndexConfig.model_validate_json(args.config.read_text(encoding="utf-8"))
            result = build_index(args.database, args.t06_manifest, args.clean_file, args.reviews,
                                 args.catalog, args.output_root, args.version, config,
                                 gold_dir=args.gold_dir, query_annotations=args.query_annotations)
        else:
            docs, config, manifest = load_index(args.index_dir)
            aliases, catalog_sha = alias_map(args.catalog)
            if catalog_sha != manifest["catalog_sha256"]:
                raise ValueError("catalog differs from T13 index version")
            result = query(docs, args.text, aliases, config)
    except (ValueError, OSError, KeyError, TypeError) as error:
        parser.error(str(error))
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
