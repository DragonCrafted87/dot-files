"""Plan and apply Jellyfin library moves from a small job file."""

from os import chdir
from os import environ
from os import getcwd
from os import walk
from os.path import exists
from pathlib import Path
from re import compile as compile_re
from shutil import move

from .pool import encoding_executor
from .pool import wait_jobs
from .video_crop import video_crop_encode

_YEAR_RE = compile_re(r"^\d{4}$")
_ID_RE = compile_re(r"^(?:tvdb-\d+|tmdb-\d+|imdb-tt\d+)$")
_TAG_RE = compile_re(r"^.+ \(\d{4}\) \{(?:tvdb-\d+|tmdb-\d+|imdb-tt\d+)\}$")

DEFAULT_MEDIA_ROOT = environ.get(
    "JELLYFIN_MEDIA_ROOT", "/home/dragon/network/storage/Media"
)
DEFAULT_JOB_NAME = "jellyfin.job"
VIDEO_SUFFIXES = {".mkv", ".mp4", ".avi", ".webm", ".m4v"}
_ENCODE_VALUES = {"", "crop", "none"}
_SKIP_DIRS = {"original"}


def _work_root(search_dir):
    if search_dir in (None, "", "."):
        return Path(".")
    return Path(search_dir)


def _cwd_search(search_dir):
    return search_dir in (None, "", ".")


def _already_cropped(source):
    parts = Path(source).parts
    return bool(parts) and parts[0] == "cropped"


def list_videos(search_dir=None):
    """Videos in the working directory and its folders.

    ``original/`` holds sources archived by crop encode. A file under
    ``cropped/`` is listed only when the same relative path is not still
    sitting in the working tree.
    """
    root = _work_root(search_dir)
    if not root.is_dir():
        return root, []
    found = []
    for dirpath, dirnames, filenames in walk(root):
        dirnames[:] = [
            name
            for name in dirnames
            if name not in _SKIP_DIRS and not name.startswith(".")
        ]
        for name in filenames:
            path = Path(dirpath) / name
            if path.is_file() and path.suffix.lower() in VIDEO_SUFFIXES:
                found.append(path)
    raw_rels = set()
    selected = []
    cropped_only = []
    for path in found:
        rel = path.relative_to(root).as_posix()
        if rel.startswith("cropped/"):
            cropped_only.append((rel[len("cropped/") :], path))
            continue
        raw_rels.add(rel)
        selected.append(path)
    for rel, path in cropped_only:
        if rel not in raw_rels:
            selected.append(path)
    selected.sort(key=lambda path: path.relative_to(root).as_posix())
    return root, selected


def _with_suffix(name):
    path = Path(name)
    if path.suffix.lower() in VIDEO_SUFFIXES:
        return path.as_posix()
    return f"{path.as_posix()}.mkv"


def _parse_mapping(line):
    pieces = [piece.strip() for piece in line.split("|")]
    if len(pieces) > 3:
        raise ValueError(f"episode line has too many fields: {line}")
    source = pieces[0]
    title = pieces[1] if len(pieces) > 1 else ""
    count = 1
    if len(pieces) == 3 and pieces[2]:
        if not pieces[2].isdigit() or int(pieces[2]) < 1:
            raise ValueError(f"episode count must be a positive integer: {line}")
        count = int(pieces[2])
    if source:
        source = _with_suffix(source)
    return source, title, count


def _episode_mark(season, start, count):
    mark = f"s{season:02d}e{start:02d}"
    if count == 1:
        return mark
    end = start + count - 1
    return f"{mark}-e{end:02d}"


def parse_job(text):
    job = {
        "kind": "",
        "root": "",
        "encode": "",
        "title": "",
        "year": "",
        "id": "",
        "collection": "",
        "feature": "",
        "feature_as": "",
        "extras": [],
        "seasons": {},
    }
    section = "meta"
    season = None
    episode = 1
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        lower = line.lower()
        if lower.startswith("kind:"):
            job["kind"] = line.split(":", 1)[1].strip().lower()
            section = "meta"
            continue
        if lower.startswith("root:"):
            job["root"] = line.split(":", 1)[1].strip()
            continue
        if lower.startswith("encode:"):
            job["encode"] = line.split(":", 1)[1].strip().lower()
            continue
        if lower.startswith("title:") or lower.startswith("show:"):
            job["title"] = line.split(":", 1)[1].strip()
            continue
        if lower.startswith("year:"):
            job["year"] = line.split(":", 1)[1].strip()
            continue
        if lower.startswith("id:"):
            job["id"] = line.split(":", 1)[1].strip()
            continue
        if lower.startswith("collection:"):
            job["collection"] = line.split(":", 1)[1].strip()
            continue
        if lower.startswith("feature:"):
            job["feature"] = _with_suffix(line.split(":", 1)[1].strip())
            section = "meta"
            continue
        if lower.startswith("feature-as:"):
            job["feature_as"] = line.split(":", 1)[1].strip()
            continue
        if lower == "extras:" or lower.startswith("extras:"):
            section = "extras"
            rest = line.split(":", 1)[1].strip()
            if rest:
                source, title, _count = _parse_mapping(rest)
                job["extras"].append((source, title or Path(source).stem))
            continue
        if lower.startswith("season:"):
            season = int(line.split(":", 1)[1].strip())
            episode = 1
            job["seasons"].setdefault(season, [])
            section = "season"
            continue
        if lower.startswith("episode:"):
            episode = int(line.split(":", 1)[1].strip())
            continue
        if section == "extras":
            source, title, _count = _parse_mapping(line)
            job["extras"].append((source, title or Path(source).stem))
            continue
        if section == "season":
            if season is None:
                raise ValueError("episode line before season:")
            source, title, count = _parse_mapping(line)
            if not source and not title:
                raise ValueError(f"episode line needs a source or a title: {raw}")
            job["seasons"][season].append((episode, count, source, title))
            episode += count
            continue
        raise ValueError(f"unrecognized job line: {raw}")
    if job["encode"] not in _ENCODE_VALUES:
        raise ValueError("encode must be crop or none")
    return job


def load_job(path):
    return parse_job(Path(path).read_text(encoding="utf-8"))


def _provider_id(value):
    text = value.strip()
    if text.startswith("{") and text.endswith("}"):
        text = text[1:-1].strip()
    if not _ID_RE.match(text):
        raise ValueError("id must look like tvdb-123, tmdb-123, or imdb-tt123")
    return text


def folder_tag(job):
    title = job["title"].strip()
    if not title:
        raise ValueError("job needs title: or show:")
    year = job["year"].strip()
    provider = job["id"].strip()
    if year or provider:
        if not year or not provider:
            raise ValueError("job needs both year: and id:")
        if not _YEAR_RE.match(year):
            raise ValueError("year must be four digits")
        if _TAG_RE.match(title):
            raise ValueError("title already includes a year and id")
        return f"{title} ({year}) {{{_provider_id(provider)}}}"
    if _TAG_RE.match(title):
        return title
    raise ValueError(
        "set year: and id:, or title: 'Name (YEAR) {tvdb-…|tmdb-…|imdb-tt…}'"
    )


def library_root(job):
    if job["root"]:
        return Path(job["root"])
    media = Path(DEFAULT_MEDIA_ROOT)
    if job["kind"] == "movie":
        return media / "movies"
    if job["kind"] == "tv":
        return media / "tv"
    raise ValueError("job kind must be movie or tv")


def locate_source(source, search_dir, encode):
    """Return ``(library_path, raw_path)``.

    ``raw_path`` is set when crop encode still has to run. The library
    path is the file the move will take.
    """
    if not source:
        return None, None
    root = _work_root(search_dir)
    if _already_cropped(source):
        return root / source, None
    raw = root / source
    cropped = root / "cropped" / source
    library = raw
    pending = None
    bare_in_cropped = (
        len(Path(source).parts) == 1
        and _cwd_search(search_dir)
        and (root / "cropped").is_dir()
    )
    if encode == "crop":
        library = cropped
        if raw.exists():
            pending = raw
    elif not raw.exists() and (cropped.exists() or bare_in_cropped):
        library = cropped
    return library, pending


def _job_sources(job):
    if job["kind"] == "movie":
        if job["feature"]:
            yield job["feature"]
        for source, _title in job["extras"]:
            if source:
                yield source
        return
    if job["kind"] != "tv":
        return
    for _season, episodes in sorted(job["seasons"].items()):
        for _start, _count, source, _title in episodes:
            if source:
                yield source


def pending_encodes(job, search_dir=None):
    encode = job.get("encode", "")
    pending = []
    for source in _job_sources(job):
        library, raw = locate_source(source, search_dir, encode)
        if raw is not None:
            pending.append((raw, library))
    return pending


def planned_moves(job, search_dir=None):
    encode = job.get("encode", "")

    def place(source):
        library, _raw = locate_source(source, search_dir, encode)
        return library

    dest_root = library_root(job)
    tag = folder_tag(job)
    moves = []
    if job["kind"] == "movie":
        if job["collection"]:
            movie_dir = dest_root / job["collection"] / tag
        else:
            movie_dir = dest_root / tag
        feature_name = job["feature_as"] or tag
        if job["feature"]:
            moves.append((place(job["feature"]), movie_dir / f"{feature_name}.mkv"))
        for source, title in job["extras"]:
            extra_name = title if title.lower().endswith(".mkv") else f"{title}.mkv"
            moves.append((place(source), movie_dir / "extras" / extra_name))
        return moves
    if job["kind"] == "tv":
        show_dir = dest_root / tag
        for season, episodes in sorted(job["seasons"].items()):
            season_dir = show_dir / f"Season {season:02d}"
            for start, count, source, title in episodes:
                if not title:
                    raise ValueError(
                        f"{source or 'skipped episode'} is missing an episode title"
                    )
                dest_name = (
                    f"{tag} - {_episode_mark(season, start, count)} - {title}.mkv"
                )
                dest = season_dir / dest_name
                if not source:
                    moves.append((None, dest))
                    continue
                moves.append((place(source), dest))
        return moves
    raise ValueError("job kind must be movie or tv")


def print_plan(moves, pending=()):
    pending_raw = {library: raw for raw, library in pending}
    if not moves:
        print("no moves planned")
        return False
    missing = False
    for source, dest in moves:
        if source is None:
            print(f"skip {dest.name}")
            continue
        raw = pending_raw.get(source)
        if raw is not None and raw.exists():
            print(f"encode {raw} -> {source}")
            print(f"{source} -> {dest}")
            continue
        if source.exists():
            print(f"{source} -> {dest}")
            continue
        missing = True
        print(f"{source} -> {dest}  MISSING SOURCE")
    return not missing


def apply_moves(moves):
    for source, dest in moves:
        if source is None:
            continue
        if not source.exists():
            raise FileNotFoundError(source)
        dest.parent.mkdir(parents=True, exist_ok=True)
        print(f"mv {source} -> {dest}")
        move(str(source), str(dest))


def run_encodes(pending, search_dir=None):
    if not pending:
        return True
    root = _work_root(search_dir)
    previous = getcwd()
    try:
        chdir(root)
        futures = []
        for raw, library in pending:
            raw_rel = Path(raw).relative_to(root).as_posix()
            output = Path(library).relative_to(root / "cropped").as_posix()
            futures.append(
                encoding_executor().submit(video_crop_encode, raw_rel, output)
            )
        results = wait_jobs(futures, label="Encode")
    finally:
        chdir(previous)
    return all(not str(result).startswith("Failed") for result in results)


def confirm_and_apply(moves, pending=(), search_dir=None):
    ok = print_plan(moves, pending)
    if not moves:
        return
    if not ok:
        print("abort: missing source files")
        return
    answer = input("Move these files? [y/N] ").strip().lower()
    if answer not in ("y", "yes"):
        print("cancelled")
        return
    if pending and not run_encodes(pending, search_dir):
        print("abort: crop encode failed")
        return
    apply_moves(moves)


def _title_fields(title):
    if title and _TAG_RE.match(title):
        return [f"title: {title}"]
    return [
        f"title: {title or 'TITLE'}",
        "year:",
        "id:",
        "# id is tvdb-123, tmdb-123, or imdb-tt123",
    ]


def write_template(kind, search_dir=None, job_path=DEFAULT_JOB_NAME, title=""):
    source_root, files = list_videos(search_dir)
    if exists(job_path):
        raise FileExistsError(job_path)
    kind = kind.lower()
    media = Path(DEFAULT_MEDIA_ROOT)
    folder = "movies" if kind == "movie" else "tv"
    labels = [path.relative_to(source_root).as_posix() for path in files]
    lines = [
        f"kind: {kind}",
        f"root: {media / folder}",
        "# encode: crop runs cropdetect + h264/flac before the move.",
        "# encode: none leaves each source where it is.",
        "encode: crop",
        *_title_fields(title),
        "",
        f"# sources listed from {source_root.resolve()}",
    ]
    if kind == "movie":
        lines.append("# collection: Optional Franchise Folder")
        if labels:
            lines.append(f"feature: {labels[0]}")
        else:
            lines.append("feature: FEATURE.mkv")
        lines.append("# feature-as: TITLE (YEAR) {imdb-tt...} - Extended Cut")
        lines.append("extras:")
        for label in labels[1:]:
            lines.append(f"{label} | ")
    else:
        lines.append("season: 1")
        lines.append("# episode: 1")
        lines.append("# A blank source keeps that episode number and skips the file:")
        lines.append("#  | Missing Episode Title")
        lines.append("# A DVD title that joined two episodes uses a count:")
        lines.append("# SOURCE | First Title & Second Title | 2")
        if labels:
            for label in labels:
                lines.append(f"{label} | ")
        else:
            lines.append("SOURCE | Episode Title")
    Path(job_path).write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {job_path} ({len(files)} source files from {source_root})")
    return job_path
