"""Application settings with Pydantic validation and TOML/env var support."""

import logging
import tomllib
from pathlib import Path
from typing import Any, ClassVar, Final

from pydantic import Field
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

logger = logging.getLogger(__name__)

# TOML keys whose setting has a different name
_SECTION_ALIASES: Final[dict[tuple[str, str], str]] = {
    ("device", "path"): "device",
    ("emby", "url"): "emby_url",
    ("emby", "api_key"): "emby_api_key",
}
_SECTIONS: Final = frozenset(
    {"metadata", "paths", "device", "ripping", "notifications", "emby"}
)


class Settings(BaseSettings):
    """Ripper configuration loaded from env vars, TOML, or defaults."""

    model_config = SettingsConfigDict(
        env_prefix="RIPPER_",
    )

    CONFIG_PATH: ClassVar[Path] = Path.home() / ".config" / "ripper" / "config.toml"

    # Metadata
    tmdb_api_key: str = ""
    auto_lookup: bool = True
    fuzzy_threshold: int = Field(default=75, ge=0, le=100)
    discdb_enabled: bool = True

    # Paths
    staging_dir: Path = Path("/mnt/media/Rips-Staging")
    movies_dir: Path = Path("/mnt/media/Movies")
    tv_dir: Path = Path("/mnt/media/TV")

    # Device
    device: str = "/dev/sr0"
    auto_eject: bool = True

    # Ripping thresholds (seconds)
    min_main_length: int = Field(
        default=3600,
        ge=0,
        description="Minimum seconds for main feature",
    )
    min_extra_length: int = Field(
        default=30,
        ge=0,
        description="Skip titles shorter than this",
    )

    # Notifications
    notify_terminal: bool = True
    notify_slack_webhook_url: str = ""

    # Emby library scan after each rip (both needed to enable)
    emby_url: str = ""
    emby_api_key: str = ""

    @classmethod
    def _load_toml_settings(cls) -> dict[str, Any]:
        """Load config TOML, flattening sections into setting names."""
        if not cls.CONFIG_PATH.exists():
            return {}
        with cls.CONFIG_PATH.open("rb") as f:
            data: dict[str, Any] = tomllib.load(f)

        flattened: dict[str, Any] = {}
        for key, value in data.items():
            if key in _SECTIONS and isinstance(value, dict):
                section: dict[str, Any] = value
                for name, item in section.items():
                    flattened[_SECTION_ALIASES.get((key, name), name)] = item
            else:
                flattened[key] = value

        unknown = sorted(flattened.keys() - cls.model_fields.keys())
        if unknown:
            logger.warning(
                "Ignoring unknown settings in %s: %s",
                cls.CONFIG_PATH,
                ", ".join(unknown),
            )
        return {k: v for k, v in flattened.items() if k in cls.model_fields}

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[Any, ...]:
        """Load from init kwargs, then env vars, then TOML file."""
        return (init_settings, env_settings, cls._load_toml_settings)
