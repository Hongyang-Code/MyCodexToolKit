"""Query an external catalog or verify its structure and source PDF."""
import argparse
import hashlib
import json
import unicodedata
from collections import defaultdict
from pathlib import Path


def normalize(value):
    return "".join(c for c in unicodedata.normalize("NFKC", value).casefold() if c.isalnum())


def validate(data, source=None):
    groups = defaultdict(list)
    if not isinstance(data, dict) or not data.get("edition") or not data.get("entries"):
        raise ValueError("Missing edition or entries")
    for item in data["entries"]:
        if not isinstance(item, dict) or not item.get("domain") or not item.get("full_name"):
            raise ValueError("Missing domain or full_name")
        if item.get("kind") not in ("conference", "journal") or item.get("rank") not in ("A", "B", "C"):
            raise ValueError("Invalid kind or rank")
        if any(type(item.get(key)) is not int or item[key] < 1 for key in ("page", "number")):
            raise ValueError("Invalid page or number")
        groups[item["domain"], item["kind"], item["rank"]].append(item["number"])
    if any(numbers != list(range(1, len(numbers) + 1)) for numbers in groups.values()):
        raise ValueError("Non-sequential catalog group")
    if data["edition"] == "2026年第七版":
        if len(data["entries"]) != 681 or len(groups) != 60 or len({key[0] for key in groups}) != 10:
            raise ValueError("Unexpected size for the archived edition")
        if any(not 2 <= item["page"] <= 72 for item in data["entries"]):
            raise ValueError("Unexpected page for the archived edition")
    if source is not None and hashlib.sha256(source.read_bytes()).hexdigest() != data.get("source_sha256"):
        raise ValueError("Source digest missing or mismatched")


def lookup(query, data):
    key = normalize(query)
    if not key:
        raise ValueError("Empty venue name")
    matches = [item for item in data["entries"]
               if key in (normalize(item["full_name"]), normalize(item.get("abbreviation") or ""))]
    return {"query": query, "matches": matches,
            "match_status": "matched" if matches else "unmatched_check_aliases"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--source", type=Path)
    parser.add_argument("query", nargs="?")
    args = parser.parse_args()
    try:
        data = json.loads(args.catalog.read_text(encoding="utf-8-sig"))
        validate(data, args.source)
        result = {key: data.get(key) for key in ("edition", "status", "limitation")}
        result.update(entries=len(data["entries"]), source_checked=args.source is not None)
        if args.query is not None:
            result.update(lookup(args.query, data))
    except (TypeError, ValueError, OSError) as error:
        parser.error(str(error))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
