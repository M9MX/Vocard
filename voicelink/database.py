"""Asynchronous database access for the remote Turso database."""

import asyncio
import copy
import json
import logging
import time
from typing import Any, Dict, List, Mapping, Optional, Sequence

from .config import Config

logger = logging.getLogger("vocard.db")


class DatabaseHandler:
    _database_url: Optional[str] = None
    _auth_token: Optional[str] = None
    _lock = asyncio.Lock()
    _settings_buffer: Dict[int, Dict[str, Any]] = {}
    _users_buffer: Dict[int, Dict[str, Any]] = {}
    _settings_last_access: Dict[int, float] = {}
    _users_last_access: Dict[int, float] = {}
    _cache_ttl = 300
    _max_cache_size = 10000
    _cas_retries = 5

    _settings_table = "guild_settings"
    _users_table = "users"
    _user_base: Dict[str, Any] = {
        "_id": 0,
        "playlist": {
            "200": {
                "tracks": [],
                "perms": {"read": [], "write": [], "remove": []},
                "name": "Favourite",
                "type": "playlist",
            }
        },
        "history": [],
        "inbox": [],
    }

    @classmethod
    def _connect(cls):
        import turso_serverless

        return turso_serverless.connect(
            cls._database_url,
            auth_token=cls._auth_token,
        )

    @classmethod
    def _execute_sync(
        cls,
        query: str,
        parameters: Sequence[Any] = (),
        *,
        fetch: Optional[str] = None,
    ):
        connection = cls._connect()
        try:
            cursor = connection.execute(query, tuple(parameters))
            if fetch == "one":
                return cursor.fetchone()
            if fetch == "all":
                return cursor.fetchall()
            connection.commit()
            return cursor.rowcount
        finally:
            connection.close()

    @classmethod
    async def _execute(
        cls,
        query: str,
        parameters: Sequence[Any] = (),
        *,
        fetch: Optional[str] = None,
    ):
        try:
            return await asyncio.to_thread(
                cls._execute_sync,
                query,
                parameters,
                fetch=fetch,
            )
        except Exception as exc:
            logger.error("Turso database request failed (%s)", type(exc).__name__)
            raise ConnectionError("Turso database request failed") from None

    @classmethod
    async def init(cls, database_url: str, auth_token: str) -> None:
        if not database_url or not auth_token:
            raise ValueError("TURSO_DATABASE_URL and TURSO_AUTH_TOKEN are required.")

        async with cls._lock:
            if cls._database_url:
                if cls._database_url != database_url or cls._auth_token != auth_token:
                    raise RuntimeError("The database handler is already initialized.")
                return

            cls._database_url = database_url
            cls._auth_token = auth_token
            try:
                await cls._execute(
                    f"""CREATE TABLE IF NOT EXISTS {cls._settings_table} (
                        guild_id INTEGER PRIMARY KEY,
                        document TEXT NOT NULL
                    )"""
                )
                await cls._execute(
                    f"""CREATE TABLE IF NOT EXISTS {cls._users_table} (
                        user_id INTEGER PRIMARY KEY,
                        document TEXT NOT NULL
                    )"""
                )
                await cls._execute("SELECT 1", fetch="one")
            except Exception:
                cls._database_url = None
                cls._auth_token = None
                cls._settings_buffer.clear()
                cls._users_buffer.clear()
                cls._settings_last_access.clear()
                cls._users_last_access.clear()
                logger.error("Turso database initialization failed.")
                raise

            logger.info("Turso database initialized.")

    @classmethod
    def _serialize(cls, document: Dict[str, Any]) -> str:
        try:
            return json.dumps(document, ensure_ascii=False, separators=(",", ":"))
        except (TypeError, ValueError):
            raise ValueError("Database documents must contain JSON-compatible values.") from None

    @classmethod
    def _decode(cls, row) -> Dict[str, Any]:
        if row is None:
            raise ConnectionError("Database document query returned no result.")
        document = json.loads(row[0])
        if not isinstance(document, dict):
            raise ValueError("Stored database document must be a JSON object.")
        return document

    @classmethod
    async def _load_document(
        cls,
        table: str,
        key_column: str,
        key: int,
        default: Dict[str, Any],
    ) -> tuple[Dict[str, Any], str]:
        row = await cls._execute(
            f"SELECT document FROM {table} WHERE {key_column} = ?",
            (key,),
            fetch="one",
        )
        if row is not None:
            document = cls._decode(row)
            return document, cls._serialize(document)

        encoded = cls._serialize(default)
        await cls._execute(
            f"""INSERT INTO {table} ({key_column}, document) VALUES (?, ?)
                ON CONFLICT({key_column}) DO NOTHING""",
            (key, encoded),
        )
        row = await cls._execute(
            f"SELECT document FROM {table} WHERE {key_column} = ?",
            (key,),
            fetch="one",
        )
        document = cls._decode(row)
        return document, cls._serialize(document)

    @classmethod
    def _path_parent(
        cls,
        document: Dict[str, Any],
        path: str,
        *,
        create: bool,
    ) -> tuple[Optional[Dict[str, Any]], str]:
        parts = path.split(".")
        if not path or any(not part for part in parts):
            raise ValueError(f"Invalid document path: {path}")

        parent = document
        for part in parts[:-1]:
            value = parent.get(part)
            if value is None and create:
                value = {}
                parent[part] = value
            if not isinstance(value, dict):
                if create:
                    raise ValueError(f"Invalid document path: {path}")
                return None, parts[-1]
            parent = value
        return parent, parts[-1]

    @classmethod
    def _apply_changes(
        cls,
        document: Dict[str, Any],
        *,
        set_fields: Optional[Mapping[str, Any]] = None,
        unset_fields: Sequence[str] = (),
        append_fields: Optional[Mapping[str, Any]] = None,
        remove_values: Optional[Mapping[str, Any]] = None,
        append_limits: Optional[Mapping[str, int]] = None,
    ) -> Dict[str, Any]:
        updated = copy.deepcopy(document)

        for path, value in (set_fields or {}).items():
            parent, field = cls._path_parent(updated, path, create=True)
            parent[field] = copy.deepcopy(value)

        for path in unset_fields:
            parent, field = cls._path_parent(updated, path, create=False)
            if parent is not None:
                parent.pop(field, None)

        for path, values in (append_fields or {}).items():
            parent, field = cls._path_parent(updated, path, create=True)
            current = parent.setdefault(field, [])
            if not isinstance(current, list):
                raise ValueError(f"Cannot append to non-list document path: {path}")
            additions = values if isinstance(values, list) else [values]
            current.extend(copy.deepcopy(additions))
            if path in (append_limits or {}):
                limit = append_limits[path]
                if limit < 0:
                    current[:] = current[limit:]
                else:
                    current[:] = current[:limit]

        for path, values in (remove_values or {}).items():
            parent, field = cls._path_parent(updated, path, create=False)
            if parent is None or field not in parent:
                continue
            current = parent[field]
            if not isinstance(current, list):
                raise ValueError(f"Cannot remove values from non-list document path: {path}")
            remove = values if isinstance(values, list) else [values]
            parent[field] = [item for item in current if item not in remove]

        return updated

    @classmethod
    async def _update_document(
        cls,
        table: str,
        key_column: str,
        key: int,
        default: Dict[str, Any],
        *,
        set_fields: Optional[Mapping[str, Any]] = None,
        unset_fields: Sequence[str] = (),
        append_fields: Optional[Mapping[str, Any]] = None,
        remove_values: Optional[Mapping[str, Any]] = None,
        append_limits: Optional[Mapping[str, int]] = None,
    ) -> bool:
        for _ in range(cls._cas_retries):
            current, original = await cls._load_document(
                table, key_column, key, default
            )
            updated = cls._apply_changes(
                current,
                set_fields=set_fields,
                unset_fields=unset_fields,
                append_fields=append_fields,
                remove_values=remove_values,
                append_limits=append_limits,
            )
            encoded = cls._serialize(updated)
            if encoded == original:
                return False

            changed = await cls._execute(
                f"UPDATE {table} SET document = ? WHERE {key_column} = ? AND document = ?",
                (encoded, key, original),
            )
            if changed:
                return True

        raise ConnectionError("Could not save document after concurrent updates.")

    @classmethod
    def _remember(
        cls,
        cache: Dict[int, Dict[str, Any]],
        access_times: Dict[int, float],
        key: int,
        document: Dict[str, Any],
    ) -> None:
        cache[key] = document
        access_times[key] = time.monotonic()

    @classmethod
    async def cleanup_cache(cls) -> None:
        now = time.monotonic()
        async with cls._lock:
            for cache, access_times in (
                (cls._settings_buffer, cls._settings_last_access),
                (cls._users_buffer, cls._users_last_access),
            ):
                expired = [
                    key for key, accessed in access_times.items()
                    if now - accessed > cls._cache_ttl
                ]
                for key in expired:
                    cache.pop(key, None)
                    access_times.pop(key, None)

                while len(cache) > cls._max_cache_size:
                    oldest = min(access_times, key=access_times.get)
                    cache.pop(oldest, None)
                    access_times.pop(oldest, None)

    @classmethod
    def get_cached_settings(cls, guild_id: int) -> Dict[str, Any]:
        cached = cls._settings_buffer.get(guild_id)
        if cached is None:
            return {}
        cls._settings_last_access[guild_id] = time.monotonic()
        return copy.deepcopy(cached)

    @classmethod
    async def get_settings(
        cls,
        guild_id: int,
        *,
        deep_copy: bool = True,
        force_refresh: bool = False,
    ) -> Dict[str, Any]:
        async with cls._lock:
            if force_refresh or guild_id not in cls._settings_buffer:
                default = {"_id": guild_id}
                document, _ = await cls._load_document(
                    cls._settings_table, "guild_id", guild_id, default
                )
                cls._remember(
                    cls._settings_buffer,
                    cls._settings_last_access,
                    guild_id,
                    document,
                )
            else:
                cls._settings_last_access[guild_id] = time.monotonic()

            cached = cls._settings_buffer[guild_id]
            return copy.deepcopy(cached) if deep_copy else cached

    @classmethod
    async def update_settings(
        cls,
        guild_id: int,
        *,
        set_fields: Optional[Mapping[str, Any]] = None,
        unset_fields: Sequence[str] = (),
    ) -> bool:
        async with cls._lock:
            changed = await cls._update_document(
                cls._settings_table,
                "guild_id",
                guild_id,
                {"_id": guild_id},
                set_fields=set_fields,
                unset_fields=unset_fields,
            )
            if changed:
                current, _ = await cls._load_document(
                    cls._settings_table,
                    "guild_id",
                    guild_id,
                    {"_id": guild_id},
                )
                cls._remember(
                    cls._settings_buffer,
                    cls._settings_last_access,
                    guild_id,
                    current,
                )
            return changed

    @classmethod
    def _default_user(cls, user_id: int) -> Dict[str, Any]:
        user = copy.deepcopy(cls._user_base)
        user["_id"] = user_id
        user["playlist"]["200"]["name"] = Config().get_playlist_config()[2]
        return user

    @classmethod
    async def get_user(
        cls,
        user_id: int,
        *,
        d_type: Optional[str] = None,
        need_copy: bool = True,
        force_refresh: bool = False,
    ) -> Dict[str, Any]:
        async with cls._lock:
            if force_refresh or user_id not in cls._users_buffer:
                document, _ = await cls._load_document(
                    cls._users_table, "user_id", user_id, cls._default_user(user_id)
                )
                cls._remember(
                    cls._users_buffer,
                    cls._users_last_access,
                    user_id,
                    document,
                )
            else:
                cls._users_last_access[user_id] = time.monotonic()

            user = cls._users_buffer[user_id]
            if d_type:
                if d_type not in cls._user_base:
                    raise ValueError(f"Invalid data type: {d_type}")
                user = user.setdefault(d_type, copy.deepcopy(cls._user_base.get(d_type)))
            return copy.deepcopy(user) if need_copy else user

    @classmethod
    async def update_user(
        cls,
        user_id: int,
        *,
        set_fields: Optional[Mapping[str, Any]] = None,
        unset_fields: Sequence[str] = (),
        append_fields: Optional[Mapping[str, Any]] = None,
        remove_values: Optional[Mapping[str, Any]] = None,
        append_limits: Optional[Mapping[str, int]] = None,
    ) -> bool:
        async with cls._lock:
            changed = await cls._update_document(
                cls._users_table,
                "user_id",
                user_id,
                cls._default_user(user_id),
                set_fields=set_fields,
                unset_fields=unset_fields,
                append_fields=append_fields,
                remove_values=remove_values,
                append_limits=append_limits,
            )
            if changed:
                current, _ = await cls._load_document(
                    cls._users_table,
                    "user_id",
                    user_id,
                    cls._default_user(user_id),
                )
                cls._remember(
                    cls._users_buffer,
                    cls._users_last_access,
                    user_id,
                    current,
                )
            return changed

    @classmethod
    async def delete_user(cls, user_id: int) -> bool:
        async with cls._lock:
            deleted = await cls._execute(
                f"DELETE FROM {cls._users_table} WHERE user_id = ?",
                (user_id,),
            )
            cls._users_buffer.pop(user_id, None)
            cls._users_last_access.pop(user_id, None)
            return bool(deleted)

    @classmethod
    async def get_users_by_criteria(
        cls,
        criteria: Dict[str, Any],
        *,
        limit: Optional[int] = None,
        skip: int = 0,
    ) -> List[Dict[str, Any]]:
        rows = await cls._execute(
            f"SELECT document FROM {cls._users_table} ORDER BY user_id",
            fetch="all",
        )
        users = [cls._decode(row) for row in rows]

        def matches(document: Dict[str, Any]) -> bool:
            for path, expected in criteria.items():
                parent, field = cls._path_parent(document, path, create=False)
                if parent is None or parent.get(field) != expected:
                    return False
            return True

        matched = [user for user in users if matches(user)]
        matched = matched[max(skip, 0):]
        if limit:
            matched = matched[:max(limit, 0)]

        now = time.monotonic()
        async with cls._lock:
            for user in matched:
                cls._remember(
                    cls._users_buffer,
                    cls._users_last_access,
                    user["_id"],
                    user,
                )
        return matched

    @classmethod
    async def import_document(
        cls,
        collection: str,
        document: Dict[str, Any],
    ) -> None:
        if collection == "Settings":
            table, key_column = cls._settings_table, "guild_id"
        elif collection == "Users":
            table, key_column = cls._users_table, "user_id"
        else:
            raise ValueError("Collection must be Settings or Users.")

        key = document.get("_id")
        if isinstance(key, dict) and "$numberLong" in key:
            key = int(key["$numberLong"])
        if not isinstance(key, int):
            raise ValueError("Imported documents must have an integer _id.")

        imported = copy.deepcopy(document)
        imported["_id"] = key
        async with cls._lock:
            await cls._execute(
                f"""INSERT INTO {table} ({key_column}, document) VALUES (?, ?)
                    ON CONFLICT({key_column}) DO UPDATE SET document = excluded.document""",
                (key, cls._serialize(imported)),
            )
            cache = cls._settings_buffer if collection == "Settings" else cls._users_buffer
            access_times = (
                cls._settings_last_access if collection == "Settings"
                else cls._users_last_access
            )
            cls._remember(cache, access_times, key, imported)
