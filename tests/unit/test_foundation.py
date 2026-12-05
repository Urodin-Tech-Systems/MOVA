from __future__ import annotations

from config.settings.base import env_bool, parse_database_url
from shared.ids import uuid7


def test_uuid7_is_version_7_and_time_ordered():
    values = [uuid7() for _ in range(100)]

    assert all(value.version == 7 for value in values)
    assert len(set(values)) == len(values)

    timestamps = [value.int >> 80 for value in values]
    assert timestamps == sorted(timestamps)


def test_parse_database_url_decodes_credentials():
    config = parse_database_url(
        "postgresql://mova_app:p%40ss@db.example.com:6543/mova"
    )

    assert config["ENGINE"] == "django.db.backends.postgresql"
    assert config["NAME"] == "mova"
    assert config["USER"] == "mova_app"
    assert config["PASSWORD"] == "p@ss"
    assert config["HOST"] == "db.example.com"
    assert config["PORT"] == "6543"
    assert config["OPTIONS"]["connect_timeout"] == 5


def test_env_bool_accepts_common_true_values(monkeypatch):
    monkeypatch.setenv("MOVA_FLAG", "yes")
    assert env_bool("MOVA_FLAG") is True

    monkeypatch.setenv("MOVA_FLAG", "0")
    assert env_bool("MOVA_FLAG", default=True) is False

    monkeypatch.delenv("MOVA_FLAG")
    assert env_bool("MOVA_FLAG", default=True) is True
