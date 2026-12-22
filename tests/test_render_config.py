import importlib.util
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT_DIR = Path(__file__).resolve().parents[1]


def load_render_start():
    aiohttp_stub = types.ModuleType("aiohttp")
    aiohttp_stub.web = types.SimpleNamespace()
    dotenv_stub = types.ModuleType("dotenv")
    dotenv_stub.load_dotenv = lambda: None
    with patch.dict(sys.modules, {"aiohttp": aiohttp_stub, "dotenv": dotenv_stub}):
        spec = importlib.util.spec_from_file_location(
            "_vocard_render_start_test",
            ROOT_DIR / "render_start.py",
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return module


def load_config():
    dotenv_stub = types.ModuleType("dotenv")
    dotenv_stub.load_dotenv = lambda: None
    enums_stub = types.ModuleType("voicelink.enums")

    class SearchType:
        YOUTUBE = "youtube"

        @classmethod
        def from_platform(cls, platform):
            return cls.YOUTUBE

    enums_stub.SearchType = SearchType
    package = sys.modules.get("voicelink")
    if package is None:
        package = types.ModuleType("voicelink")
        package.__path__ = [str(ROOT_DIR / "voicelink")]
        sys.modules["voicelink"] = package

    with patch.dict(
        sys.modules,
        {"dotenv": dotenv_stub, "voicelink.enums": enums_stub},
    ):
        spec = importlib.util.spec_from_file_location(
            "voicelink.config_for_env_test",
            ROOT_DIR / "voicelink" / "config.py",
        )
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
    return module.Config


class RenderConfigTests(unittest.TestCase):
    def setUp(self):
        self.render_start = load_render_start()
        self.environment = {
            "DISCORD_TOKEN": "dummy-discord-token",
            "DISCORD_CLIENT_ID": "123456789",
            "GENIUS_TOKEN": "dummy-genius-token",
            "TURSO_DATABASE_URL": "turso://example-db.turso.io",
            "TURSO_AUTH_TOKEN": "dummy-turso-token",
            "LAVALINK_HOST": "lavalink.example.invalid",
            "LAVALINK_PORT": "443",
            "LAVALINK_PASSWORD": "dummy-lavalink-password",
            "LAVALINK_SECURE": "true",
            "PORT": "10000",
        }

    def test_prepare_settings_creates_render_configuration_and_preserves_options(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)
            settings_path = temp_path / "settings.json"
            example_path = temp_path / "settings Example.json"
            example_path.write_text(
                json.dumps({
                    "token": "placeholder",
                    "client_id": "placeholder",
                    "genius_token": "placeholder",
                    "turso_database_url": "placeholder",
                    "turso_auth_token": "placeholder",
                    "nodes": {
                        "DEFAULT": {
                            "identifier": "DEFAULT",
                            "yt_ratelimit": {"strategy": "LoadBalance"},
                        }
                    },
                    "playlist_settings": {"max_playlists": 7},
                }),
                encoding="utf-8",
            )

            settings, port = self.render_start.prepare_settings(
                self.environment,
                settings_path=settings_path,
                example_path=example_path,
            )

            self.assertEqual(port, 10000)
            self.assertEqual(settings["token"], self.environment["DISCORD_TOKEN"])
            self.assertEqual(settings["client_id"], 123456789)
            self.assertEqual(settings["genius_token"], self.environment["GENIUS_TOKEN"])
            self.assertEqual(settings["turso_database_url"], self.environment["TURSO_DATABASE_URL"])
            self.assertEqual(settings["turso_auth_token"], self.environment["TURSO_AUTH_TOKEN"])
            self.assertEqual(settings["nodes"]["DEFAULT"]["host"], "lavalink.example.invalid")
            self.assertEqual(settings["nodes"]["DEFAULT"]["port"], 443)
            self.assertEqual(settings["nodes"]["DEFAULT"]["password"], self.environment["LAVALINK_PASSWORD"])
            self.assertIs(settings["nodes"]["DEFAULT"]["secure"], True)
            self.assertEqual(
                settings["nodes"]["DEFAULT"]["yt_ratelimit"],
                {"strategy": "LoadBalance"},
            )
            self.assertEqual(settings["playlist_settings"], {"max_playlists": 7})
            self.assertEqual(json.loads(settings_path.read_text())["client_id"], 123456789)

    def test_optional_values_use_defaults(self):
        env = self.environment.copy()
        env.pop("GENIUS_TOKEN")
        env.pop("LAVALINK_SECURE")
        env.pop("PORT")
        values = self.render_start._required_environment(env)

        self.assertEqual(values["port"], 10000)
        self.assertIs(values["lavalink_secure"], False)

    def test_existing_settings_are_updated_without_losing_custom_options(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            settings_path = Path(temp_dir) / "settings.json"
            settings_path.write_text(
                json.dumps({
                    "token": "old-token",
                    "nodes": {"CUSTOM": {"host": "custom-host"}},
                    "playlist_settings": {"max_playlists": 9},
                }),
                encoding="utf-8",
            )

            settings, _ = self.render_start.prepare_settings(
                self.environment,
                settings_path=settings_path,
                example_path=Path(temp_dir) / "unused-template.json",
            )

        self.assertEqual(settings["playlist_settings"], {"max_playlists": 9})
        self.assertEqual(settings["nodes"]["CUSTOM"], {"host": "custom-host"})
        self.assertEqual(settings["nodes"]["DEFAULT"]["port"], 443)

    def test_missing_required_variables_are_reported_by_name(self):
        env = self.environment.copy()
        env.pop("LAVALINK_PASSWORD")
        env.pop("TURSO_AUTH_TOKEN")

        with self.assertRaisesRegex(
            RuntimeError,
            "TURSO_AUTH_TOKEN, LAVALINK_PASSWORD",
        ):
            self.render_start._required_environment(env)

    def test_invalid_secure_value_is_rejected(self):
        env = self.environment.copy()
        env["LAVALINK_SECURE"] = "sometimes"

        with self.assertRaisesRegex(RuntimeError, "LAVALINK_SECURE"):
            self.render_start._required_environment(env)

    def test_config_reads_render_environment_names(self):
        Config = load_config()
        with patch.dict("os.environ", self.environment, clear=True):
            config = Config({
                "token": "old-token",
                "client_id": "1",
                "genius_token": "old-genius",
                "nodes": {},
                "playlist_settings": {"max_playlists": 7},
            })

        self.assertEqual(config.token, self.environment["DISCORD_TOKEN"])
        self.assertEqual(config.client_id, 123456789)
        self.assertEqual(config.genius_token, self.environment["GENIUS_TOKEN"])
        self.assertEqual(config.turso_database_url, self.environment["TURSO_DATABASE_URL"])
        self.assertEqual(config.turso_auth_token, self.environment["TURSO_AUTH_TOKEN"])
        self.assertEqual(config.playlist_settings, {"max_playlists": 7})


if __name__ == "__main__":
    unittest.main()
