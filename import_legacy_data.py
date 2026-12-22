import argparse
import asyncio
import json
import os
from pathlib import Path
from typing import Any, Iterator

from voicelink.database import DatabaseHandler


def _normalize_extended_json(value: Any) -> Any:
    if isinstance(value, list):
        return [_normalize_extended_json(item) for item in value]
    if isinstance(value, dict):
        if set(value) == {"$numberLong"}:
            return int(value["$numberLong"])
        if set(value) == {"$numberInt"}:
            return int(value["$numberInt"])
        if set(value) == {"$numberDouble"}:
            return float(value["$numberDouble"])
        if set(value) == {"$numberDecimal"}:
            return float(value["$numberDecimal"])
        return {
            key: _normalize_extended_json(item)
            for key, item in value.items()
        }
    return value


def _read_documents(path: Path) -> Iterator[dict[str, Any]]:
    contents = path.read_text(encoding="utf-8").strip()
    if not contents:
        return

    try:
        parsed = json.loads(contents)
    except json.JSONDecodeError:
        parsed = [json.loads(line) for line in contents.splitlines() if line.strip()]

    documents = parsed if isinstance(parsed, list) else [parsed]
    for document in documents:
        normalized = _normalize_extended_json(document)
        if not isinstance(normalized, dict):
            raise ValueError(f"{path} must contain JSON documents.")
        yield normalized


async def _import(settings_file: Path, users_file: Path) -> None:
    database_url = os.getenv("TURSO_DATABASE_URL")
    auth_token = os.getenv("TURSO_AUTH_TOKEN")
    await DatabaseHandler.init(database_url, auth_token)

    for collection, path in (("Settings", settings_file), ("Users", users_file)):
        count = 0
        for document in _read_documents(path):
            await DatabaseHandler.import_document(collection, document)
            count += 1
        print(f"Imported {count} {collection} documents.")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Import exported Vocard settings and user documents into Turso."
    )
    parser.add_argument("--settings", required=True, type=Path)
    parser.add_argument("--users", required=True, type=Path)
    args = parser.parse_args()
    asyncio.run(_import(args.settings, args.users))


if __name__ == "__main__":
    main()
