"""Own, protect and remove the generated files for a Philosophy Shorts project."""

import errno
import inspect
import json
import os
import re
import stat
from contextlib import contextmanager
from functools import wraps
from pathlib import Path

from fastapi import HTTPException

from app.db.database import get_connection, get_db_path

PHIL_ROOT = Path(__file__).resolve().parents[3] / "data" / "media" / "philosophy"
ASSET_TYPES = {
    "audio": {".mp3", ".wav", ".txt"},
    "images": {".jpg", ".jpeg", ".png", ".webp", ".mp4", ".mov", ".webm"},
    "storyboards": {".json"},
    "subtitles": {".ass", ".srt", ".json"},
    "video": {".mp4", ".ass", ".txt"},
}


class ProjectCleanupError(RuntimeError):
    pass


def _staging_dir(project_id: int) -> Path:
    return PHIL_ROOT / ".project-deletions" / str(project_id)


@contextmanager
def _project_lock(project_id: int, *, removing: bool):
    if project_id <= 0:
        raise HTTPException(status_code=422, detail="Mã dự án không hợp lệ.")

    db_path = get_db_path()
    locks = db_path.with_name(f"{db_path.name}.project-locks")
    locks.mkdir(exist_ok=True)
    with (locks / f"philosophy-{project_id}.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                raise
            raise HTTPException(status_code=409, detail="Dự án đang được xử lý. Hãy thử lại sau.") from exc

        if not removing and _staging_dir(project_id).exists():
            raise HTTPException(status_code=409, detail="Dự án đang chờ dọn tệp. Hãy thử lại thao tác xóa.")
        yield


def project_file_operation(project_id_from, *, removing: bool = False):
    """Keep generation and deletion of the same project's files mutually exclusive."""

    def decorate(handler):
        if inspect.iscoroutinefunction(handler):
            @wraps(handler)
            async def run_async(*args, **kwargs):
                with _project_lock(project_id_from(*args, **kwargs), removing=removing):
                    return await handler(*args, **kwargs)

            return run_async

        @wraps(handler)
        def run(*args, **kwargs):
            with _project_lock(project_id_from(*args, **kwargs), removing=removing):
                return handler(*args, **kwargs)

        return run

    return decorate


def _is_link(info: os.stat_result) -> bool:
    attributes = getattr(info, "st_file_attributes", 0)
    return stat.S_ISLNK(info.st_mode) or bool(attributes & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))


def _check_directory(path: Path) -> bool:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if _is_link(info) or not stat.S_ISDIR(info.st_mode):
        raise ProjectCleanupError("Thư mục tài nguyên không an toàn để xóa.")
    return True


def _belongs_to_project(path: Path, project_id: int) -> bool:
    kind = path.parent.name
    name = path.name
    if path.suffix.lower() not in ASSET_TYPES.get(kind, ()):
        return False
    if kind == "audio" and re.fullmatch(r"proj_\d+_poll_(?:\d+\.mp3|concat\.txt)", name):
        return False
    if kind == "video" and name == f"philosophy_proj_{project_id}.mp4":
        return True
    return name.startswith(f"proj_{project_id}_") or name == f"proj_{project_id}.ass"


def _project_files(directory: Path, project_id: int):
    for kind in ASSET_TYPES:
        folder = directory / kind
        if _check_directory(folder):
            for path in folder.iterdir():
                info = path.lstat()
                if not _is_link(info) and stat.S_ISREG(info.st_mode) and _belongs_to_project(path, project_id):
                    yield path


def _json_paths(value):
    if isinstance(value, dict):
        for item in value.values():
            yield from _json_paths(item)
    elif isinstance(value, list):
        for item in value:
            yield from _json_paths(item)
    elif isinstance(value, str):
        yield value


def _asset_key(value: str | None, project_id: int) -> Path | None:
    if not value or "\x00" in value:
        return None
    path = Path(value)
    if not _belongs_to_project(path, project_id):
        return None
    if not path.is_absolute():
        path = PHIL_ROOT.parents[2] / path
    path = Path(os.path.abspath(path))
    if path.parent.parent != PHIL_ROOT:
        return None
    return path


def _other_export_paths(linked_content: int | None, project_id: int):
    published = PHIL_ROOT.parents[1] / "published"
    if not _check_directory(published):
        return
    for package_file in (*published.glob("content_*.json"), *published.glob("*/content_*.json")):
        if _is_link(package_file.parent.lstat()):
            continue
        info = package_file.lstat()
        if _is_link(info) or not stat.S_ISREG(info.st_mode):
            continue
        package = json.loads(package_file.read_text(encoding="utf-8"))
        if linked_content is not None and package.get("content_id") == linked_content:
            continue
        for value in _json_paths(package.get("media")):
            if path := _asset_key(value, project_id):
                yield path


def _protected_paths(conn, project, project_id: int) -> tuple[set[Path], list[int]]:
    protected: set[Path] = set()
    keep_content_ids = set()
    for other in conn.execute(
        """SELECT published_content_id, voice_path, word_timestamps_path, ass_path, video_path,
                  storyboard_json, audio_plan_json FROM philosophy_projects WHERE id != ?""",
        (project_id,),
    ):
        keep_content_ids.add(other["published_content_id"])
        references = [other[column] for column in ("voice_path", "word_timestamps_path", "ass_path", "video_path")]
        for field in ("storyboard_json", "audio_plan_json"):
            references.extend(_json_paths(json.loads(other[field] or "{}")))
        protected.update(path for value in references if (path := _asset_key(value, project_id)))

    run_id = project["run_id"] or f"phil-{project_id}"
    linked_content = project["published_content_id"]
    protected.update(_other_export_paths(linked_content, project_id))
    own_media = []
    for asset in conn.execute("SELECT id, run_id, content_id, file_path FROM media_assets"):
        if not (path := _asset_key(asset["file_path"], project_id)):
            continue
        content_id = asset["content_id"]
        shared_content = content_id is not None and content_id in keep_content_ids
        if not shared_content and linked_content is not None and content_id == linked_content and asset["run_id"] == run_id:
            own_media.append(asset["id"])
        else:
            protected.add(path)
    return protected, own_media


def _remove_empty_stage(stage: Path) -> None:
    for kind in ASSET_TYPES:
        folder = stage / kind
        if _check_directory(folder) and not any(folder.iterdir()):
            folder.rmdir()
    if stage.exists() and not any(stage.iterdir()):
        stage.rmdir()


def _restore_staged_files(stage: Path, project_id: int) -> None:
    for staged in _project_files(stage, project_id):
        folder = PHIL_ROOT / staged.parent.name
        if not _check_directory(folder):
            folder.mkdir()
        source = folder / staged.name
        if os.path.lexists(source):
            raise ProjectCleanupError("Tệp đã thay đổi trong lúc dọn. Không thể tự khôi phục.")
        staged.replace(source)
    _remove_empty_stage(stage)


def remove_project_and_files(project_id: int) -> dict[str, int]:
    """Remove the selected row and its own assets, with reversible moves until SQLite commits."""
    stage = _staging_dir(project_id)
    counts = {"deleted_files": 0, "retained_shared_files": 0, "pending_files": 0, "pending_directories": 0}
    if PHIL_ROOT.resolve() != PHIL_ROOT:
        raise ProjectCleanupError("Thư mục tài nguyên không an toàn để xóa.")
    _check_directory(PHIL_ROOT)
    _check_directory(stage.parent)
    _check_directory(stage)
    restore_on_error = False
    try:
        with get_connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            project = conn.execute(
                "SELECT run_id, published_content_id FROM philosophy_projects WHERE id = ?", (project_id,),
            ).fetchone()
            if project is not None:
                restore_on_error = True
                protected, own_media = _protected_paths(conn, project, project_id)
                if stage.exists():
                    _restore_staged_files(stage, project_id)
                for path in _project_files(PHIL_ROOT, project_id):
                    if path in protected:
                        counts["retained_shared_files"] += 1
                        continue
                    folder = stage / path.parent.name
                    folder.mkdir(parents=True, exist_ok=True)
                    path.replace(folder / path.name)
                conn.executemany("DELETE FROM media_assets WHERE id = ?", ((asset_id,) for asset_id in own_media))
                conn.execute("DELETE FROM philosophy_projects WHERE id = ?", (project_id,))
    except Exception:
        if restore_on_error and stage.exists():
            _restore_staged_files(stage, project_id)
        raise

    if stage.exists():
        for path in _project_files(stage, project_id):
            try:
                path.unlink()
                counts["deleted_files"] += 1
            except OSError:
                counts["pending_files"] += 1
        if not counts["pending_files"]:
            try:
                _remove_empty_stage(stage)
            except OSError:
                counts["pending_directories"] = 1
    return counts
