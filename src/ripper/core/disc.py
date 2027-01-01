"""Data structures for disc info, titles, and rip sessions."""

from dataclasses import dataclass
from enum import Enum, auto

from ripper.utils.formatting import fmt_duration, fmt_size


class MediaType(Enum):
    MOVIE = auto()
    TV_SHOW = auto()
    UNKNOWN = auto()


class ExtraType(Enum):
    """Emby-recognized extras folder names."""

    EXTRAS = "extras"
    BEHIND_THE_SCENES = "behind the scenes"
    DELETED_SCENES = "deleted scenes"
    FEATURETTES = "featurettes"
    INTERVIEWS = "interviews"
    SCENES = "scenes"
    SHORTS = "shorts"
    TRAILERS = "trailers"


@dataclass
class DiscDbTitleInfo:
    """Per-title data from TheDiscDB."""

    source_file: str  # e.g. "00001.mpls"
    item_title: str  # Curated content name
    item_type: str  # "MainMovie" | "Episode" | "Extra" | "Trailer" | "DeletedScene"
    season: int | None = None
    episode: int | None = None


@dataclass
class Title:
    """A single title on a disc."""

    id: int
    name: str
    duration_seconds: int
    size_bytes: int
    chapter_count: int
    source_file: str = ""  # e.g. "00249.mpls"
    output_file: str = ""  # MKV name makemkvcon will use, e.g. "Dune_t00.mkv"
    is_main_feature: bool = False
    suggested_extra_type: ExtraType | None = None
    discdb_info: DiscDbTitleInfo | None = None

    @property
    def display_name(self) -> str:
        """Curated DiscDB name if known, else the name on the disc."""
        if self.discdb_info and self.discdb_info.item_title:
            return self.discdb_info.item_title
        return self.name

    @property
    def duration_display(self) -> str:
        """Format duration as 'Xh XXm XXs'."""
        return fmt_duration(self.duration_seconds)

    @property
    def size_display(self) -> str:
        """Format size as human-readable string."""
        return fmt_size(self.size_bytes)


@dataclass
class DiscInfo:
    """Information about a scanned disc."""

    name: str
    device: str
    titles: list[Title]
    media_type: MediaType = MediaType.UNKNOWN
    content_hash: str | None = None
    # From TheDiscDB, or failing that TMDb
    title: str | None = None
    year: int | None = None

    @property
    def main_titles(self) -> list[Title]:
        return [t for t in self.titles if t.is_main_feature]

    @property
    def primary_main_title(self) -> Title | None:
        """The main feature: the largest title flagged as one."""
        return max(self.main_titles, key=lambda t: t.size_bytes, default=None)

    @property
    def extra_titles(self) -> list[Title]:
        return [t for t in self.titles if not t.is_main_feature]
