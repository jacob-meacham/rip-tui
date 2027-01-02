"""Menus and prompts. Each returns None when the user backs out."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final, Literal

from simple_term_menu import TerminalMenu

from ripper.core.disc import DiscInfo, MediaType
from ripper.metadata.matcher import clean_disc_name
from ripper.tui.display import console, print_title_table
from ripper.tui.jobs import (
    RipJob,
    RipMode,
    plan_main_feature,
    plan_movie,
    plan_multi_disc,
    plan_selected,
    plan_tv,
)
from ripper.utils.formatting import fmt_duration, fmt_size, sanitize_filename

if TYPE_CHECKING:
    from collections.abc import Sequence

    from ripper.config.settings import Settings

# Inputs that should return to the main menu from prompts.
_BACK_COMMANDS: Final = {"b", "back", "q", "quit"}

_VIEW_INFO: Final = "info"
_MENU: Final[list[tuple[str, RipMode | Literal["info"]]]] = [
    ("Movie with extras", RipMode.FULL),
    ("Main feature only", RipMode.MAIN),
    ("Multi-disc movie", RipMode.MULTI),
    ("TV episodes", RipMode.TV),
    ("Select specific titles", RipMode.SELECT),
    ("View disc info", _VIEW_INFO),
]


def ask(prompt: str) -> str | None:
    """Read a line of input. None means go back (b, q, Ctrl+C or Ctrl+D)."""
    try:
        answer = input(f"  {prompt}").strip()
    except (EOFError, KeyboardInterrupt):
        console.print()
        return None
    return None if answer.lower() in _BACK_COMMANDS else answer


def ask_yes_no(question: str, default: bool) -> bool:
    """Ask a yes/no question. Backing out counts as no."""
    answer = ask(f"{question} [{'Y/n' if default else 'y/N'}]: ")
    if answer is None:
        return False
    return answer.lower() in ("y", "yes") if answer else default


def choose_job(settings: Settings, disc_info: DiscInfo) -> RipJob | None:
    """Run the main menu until the user confirms a rip. None means quit."""
    while True:
        mode = _show_main_menu()
        if mode is None:
            return None
        if mode == _VIEW_INFO:
            print_title_table(disc_info)
            continue
        try:
            job = _plan(settings, disc_info, mode)
        except ValueError as exc:
            console.print(f"  [red]{exc}[/]")
            continue
        if job and _confirm(disc_info, job):
            return job


def show_menu(title: str, entries: Sequence[str]) -> int | None:
    """Show a single-choice menu, returning the chosen index."""
    menu = TerminalMenu(
        entries,
        title=f"  {title}",
        cycle_cursor=True,
        menu_cursor_style=("fg_cyan", "bold"),
        menu_highlight_style=("fg_cyan", "bold"),
    )
    index = menu.show()
    console.print()
    return index if isinstance(index, int) else None


def _show_main_menu() -> RipMode | Literal["info"] | None:
    console.print("\n  [bold]What do you want to rip?[/]\n")
    index = show_menu("Enter to select. Esc to quit.", [label for label, _ in _MENU])
    return None if index is None else _MENU[index][1]


def _plan(settings: Settings, disc_info: DiscInfo, mode: RipMode) -> RipJob | None:
    """Ask whatever a mode needs to know and build the job."""
    if mode == RipMode.TV:
        return _plan_tv(settings, disc_info)

    selected_ids: set[int] = set()
    if mode == RipMode.SELECT:
        selected_ids = _select_titles(disc_info)
        if not selected_ids:
            return None

    name = _ask_name("Movie name", suggested_name(disc_info))
    if name is None:
        return None
    match mode:
        case RipMode.FULL:
            return plan_movie(disc_info, name)
        case RipMode.MAIN:
            return plan_main_feature(disc_info, name)
        case RipMode.SELECT:
            return plan_selected(disc_info, name, selected_ids)
        case RipMode.MULTI:
            count = _ask_number("Number of discs", default=2, minimum=2)
            return plan_multi_disc(disc_info, name, count) if count else None


def _plan_tv(settings: Settings, disc_info: DiscInfo) -> RipJob | None:
    is_show = disc_info.media_type == MediaType.TV_SHOW
    show = _ask_name("Show name", suggested_name(disc_info) if is_show else "")
    if show is None:
        return None
    season = _ask_number("Season number", default=1, minimum=0)
    if season is None:
        return None
    return plan_tv(
        settings,
        disc_info,
        show,
        season,
        first_episode=lambda suggested: _ask_number(
            "First episode on this disc", default=suggested, minimum=1
        ),
    )


def suggested_name(disc_info: DiscInfo) -> str:
    """Best "Name (Year)" from metadata, or the disc name."""
    if disc_info.title and disc_info.year:
        return sanitize_filename(f"{disc_info.title} ({disc_info.year})")
    return sanitize_filename(disc_info.title or clean_disc_name(disc_info.name))


def _ask_name(label: str, suggested: str) -> str | None:
    """Ask for a movie or show name, made safe to use as a folder name."""
    hint = f" [{suggested}]" if suggested else ""
    while True:
        answer = ask(f"{label}{hint} (b=back): ")
        if answer is None:
            return None
        name = sanitize_filename(answer) or suggested
        if name:
            return name
        console.print("  [red]A name is needed[/]")


def _ask_number(label: str, default: int, minimum: int) -> int | None:
    while True:
        answer = ask(f"{label} [{default}] (b=back): ")
        if answer is None:
            return None
        if not answer:
            return default
        if answer.isdigit() and int(answer) >= minimum:
            return int(answer)
        console.print(f"  [red]Enter a number, {minimum} or higher[/]")


def _select_titles(disc_info: DiscInfo) -> set[int]:
    """Multi-select title list. Returns selected IDs, empty if cancelled."""
    titles = disc_info.titles
    entries = [
        f"{'*' if t.is_main_feature else ' '} {t.id:>2d}  {t.display_name[:35]:<35s}"
        f"  {t.duration_display:>11s}  {t.size_display:>8s}"
        for t in titles
    ]
    menu = TerminalMenu(
        entries,
        title="  Space to toggle, Enter to confirm, Esc to go back.",
        cycle_cursor=True,
        multi_select=True,
        show_multi_select_hint=True,
        multi_select_select_on_accept=False,
        multi_select_empty_ok=False,
        preselected_entries=[i for i, t in enumerate(titles) if t.is_main_feature],
        menu_cursor_style=("fg_cyan", "bold"),
        menu_highlight_style=("fg_cyan", "bold"),
    )
    chosen = menu.show()
    console.print()
    if chosen is None:
        return set()
    indices = [chosen] if isinstance(chosen, int) else chosen
    return {titles[i].id for i in indices}


def _confirm(disc_info: DiscInfo, job: RipJob) -> bool:
    """Show exactly what will be ripped and ask to go ahead."""
    total_size = sum(t.size_bytes for t in job.titles)
    total_duration = sum(t.duration_seconds for t in job.titles)
    console.print(f"\n  [bold]Ready to rip: {job.name}[/]")
    console.print(f"  Mode: {job.mode.value}{_mode_detail(job)}")
    console.print(
        f"  Titles: {len(job.titles)}"
        f" | ~{fmt_size(total_size)} | {fmt_duration(total_duration)}\n"
    )

    ripping = {t.id for t in job.titles}
    for t in disc_info.titles:
        episode = job.episodes.get(t.id)
        tag = f"E{episode:02d}" if episode is not None else ""
        row = (
            f"{t.id:>2d}  {tag:<4s} {t.display_name[:35]:<35s}  "
            f"{t.duration_display:>11s}  {t.size_display:>8s}"
        )
        marker, style = ("*", "") if t.id in ripping else (" ", "dim")
        console.print(f"   {marker} {row}", style=style, highlight=False, markup=False)
    console.print()
    return ask_yes_no("Start rip?", default=True)


def _mode_detail(job: RipJob) -> str:
    if job.mode == RipMode.TV:
        return f", season {job.season}"
    if job.mode == RipMode.MULTI:
        return f", {job.disc_count} discs"
    return ""
