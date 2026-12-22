import asyncio
import importlib.util
import sqlite3
import sys
import tempfile
import types
import unittest
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
voicelink_package = types.ModuleType("voicelink")
voicelink_package.__path__ = [str(REPOSITORY_ROOT / "voicelink")]
sys.modules["voicelink"] = voicelink_package

config_module = types.ModuleType("voicelink.config")


class Config:
    def get_playlist_config(self):
        return 5, 500, "Favorites"


config_module.Config = Config
sys.modules["voicelink.config"] = config_module
database_spec = importlib.util.spec_from_file_location(
    "voicelink.database",
    REPOSITORY_ROOT / "voicelink" / "database.py",
)
database_module = importlib.util.module_from_spec(database_spec)
sys.modules["voicelink.database"] = database_module
database_spec.loader.exec_module(database_module)
DatabaseHandler = database_module.DatabaseHandler


class DatabaseHandlerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        database_path = str(Path(self.temp_dir.name) / "test.db")
        self.original_connect = DatabaseHandler._connect
        DatabaseHandler._connect = classmethod(
            lambda cls: sqlite3.connect(database_path)
        )
        DatabaseHandler._database_url = None
        DatabaseHandler._auth_token = None
        DatabaseHandler._settings_buffer.clear()
        DatabaseHandler._users_buffer.clear()
        DatabaseHandler._settings_last_access.clear()
        DatabaseHandler._users_last_access.clear()
        await DatabaseHandler.init("https://example.turso.io", "test-token")

    async def asyncTearDown(self):
        DatabaseHandler._connect = self.original_connect
        DatabaseHandler._database_url = None
        DatabaseHandler._auth_token = None
        DatabaseHandler._settings_buffer.clear()
        DatabaseHandler._users_buffer.clear()
        DatabaseHandler._settings_last_access.clear()
        DatabaseHandler._users_last_access.clear()
        self.temp_dir.cleanup()

    async def test_initialization_creates_schema_and_default_records(self):
        settings = await DatabaseHandler.get_settings(123)
        user = await DatabaseHandler.get_user(456)

        self.assertEqual(settings, {"_id": 123})
        self.assertEqual(user["_id"], 456)
        self.assertEqual(user["playlist"]["200"]["name"], "Favorites")
        self.assertEqual(user["history"], [])

    async def test_nested_playlist_mutations_preserve_document_data(self):
        await DatabaseHandler.update_user(
            456,
            set_fields={
                "playlist.201": {
                    "name": "Roadtrip",
                    "tracks": [],
                    "perms": {"read": []},
                }
            },
        )
        await DatabaseHandler.update_user(
            456,
            append_fields={"playlist.201.tracks": ["track-a", "track-b"]},
        )
        await DatabaseHandler.update_user(
            456,
            remove_values={"playlist.201.tracks": "track-a"},
        )
        await DatabaseHandler.update_user(456, unset_fields=["playlist.201.perms"])

        user = await DatabaseHandler.get_user(456, force_refresh=True)
        self.assertEqual(user["playlist"]["201"]["tracks"], ["track-b"])
        self.assertNotIn("perms", user["playlist"]["201"])

    async def test_append_limit_keeps_latest_history(self):
        await DatabaseHandler.update_user(
            456,
            append_fields={"history": ["one", "two", "three"]},
            append_limits={"history": -2},
        )

        user = await DatabaseHandler.get_user(456, force_refresh=True)
        self.assertEqual(user["history"], ["two", "three"])

    async def test_settings_support_nested_json_fields(self):
        await DatabaseHandler.update_settings(
            123,
            set_fields={"default_controller.embeds": {"active": {"color": "blue"}}},
        )

        settings = await DatabaseHandler.get_settings(123, force_refresh=True)
        self.assertEqual(
            settings["default_controller"]["embeds"]["active"]["color"],
            "blue",
        )

    async def test_import_preserves_legacy_user_documents(self):
        await DatabaseHandler.import_document(
            "Users",
            {
                "_id": {"$numberLong": "789"},
                "playlist": {"200": {"tracks": ["track-id"]}},
                "history": ["history-id"],
                "inbox": [{"sender": 123}],
            },
        )

        user = await DatabaseHandler.get_user(789, force_refresh=True)
        self.assertEqual(user["playlist"]["200"]["tracks"], ["track-id"])
        self.assertEqual(user["history"], ["history-id"])
        self.assertEqual(user["inbox"], [{"sender": 123}])

    async def test_concurrent_updates_do_not_overwrite_each_other(self):
        await asyncio.gather(
            DatabaseHandler.update_user(456, set_fields={"first": 1}),
            DatabaseHandler.update_user(456, set_fields={"second": 2}),
        )

        user = await DatabaseHandler.get_user(456, force_refresh=True)
        self.assertEqual(user["first"], 1)
        self.assertEqual(user["second"], 2)


if __name__ == "__main__":
    unittest.main()
