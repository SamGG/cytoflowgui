"""Drafts: copies of a file that the user edits by hand before a step uses it (for instance the metadata
of a flowBunch). They are kept in the hidden folder of the workspace, not in a step folder, so the
output of a step is never modified:

    .cytoflow/drafts/<plugin id>/<source key>/<draft name>/<file>      the copy to edit
                                                         /draft.json   where it comes from
                                                         /backup/      earlier copies (Restart)

The source key is the id of the step that produced the original, so several drafts of one origin
sit side by side. No widget imports here."""
from __future__ import annotations

import json
import os
import re
import shutil
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .workspace import Workspace

DRAFT_FILE, BACKUP_DIR = "draft.json", "backup"
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,39}$")
RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}


class DraftError(Exception):
    pass


def check_name(name: str) -> str | None:
    """An error message when `name` cannot be the name of a draft, else None."""
    if not NAME_RE.match(name or ""):
        return "Use 1 to 40 letters, digits, '.', '_' or '-', starting with a letter or a digit."
    if name.endswith(".") or name.split(".")[0].lower() in RESERVED:
        return f"'{name}' cannot be used as a folder name."
    return None


def source_key(step_id: str, folder: str | Path) -> str:
    """Key of the origin of a draft: the id of the step that produced it, else the folder name."""
    if step_id:
        return step_id
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(folder).name).strip("._") or "folder"
    return f"external_{name[:30]}"


def _stamp(path: Path) -> dict:
    st = path.stat()
    return {"size": st.st_size,
            "mtime": datetime.fromtimestamp(st.st_mtime, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class Draft:
    name: str
    folder: Path
    file: str                  # name of the copy inside the folder
    source: str                # the original, as an absolute path
    source_step: str = ""
    created_at: str = ""
    source_size: int | None = None
    source_mtime: str = ""

    @property
    def path(self) -> Path:
        """The copy to edit."""
        return self.folder / self.file


class Drafts:
    """The drafts of one plugin in one workspace."""

    check_name = staticmethod(check_name)         # also reachable from the class, for plugins
    source_key = staticmethod(source_key)

    def __init__(self, ws: Workspace, plugin_id: str):
        self.ws, self.plugin_id = ws, plugin_id
        self.root = ws.drafts_dir(plugin_id)

    # ---- reading
    def _source_dir(self, key: str) -> Path:
        return self.root / key

    def list(self, key: str) -> list[Draft]:
        """The drafts of an origin, by name. A folder without a readable draft.json is ignored."""
        out = []
        d = self._source_dir(key)
        if d.is_dir():
            for child in sorted(d.iterdir(), key=lambda p: p.name.lower()):
                draft = self._read(child)
                if draft:
                    out.append(draft)
        return out

    @staticmethod
    def _read(folder: Path) -> Draft | None:
        try:
            data = json.loads((folder / DRAFT_FILE).read_text(encoding="utf-8"))
            return Draft(folder.name, folder, data["file"], data["source"], data.get("source_step", ""),
                         data.get("created_at", ""), data.get("source_size"), data.get("source_mtime", ""))
        except (OSError, ValueError, KeyError):
            return None

    def next_name(self, key: str, prefix: str = "draft") -> str:
        taken = {d.name.lower() for d in self.list(key)}
        n = 1
        while f"{prefix}{n}".lower() in taken:
            n += 1
        return f"{prefix}{n}"

    def relative(self, draft: Draft) -> str:
        """Path of the draft folder inside the workspace, with '/'."""
        return draft.folder.relative_to(self.ws.root).as_posix()

    def source_changed(self, draft: Draft) -> bool:
        """True when the original is not the one that was copied (changed, moved or deleted)."""
        try:
            now = _stamp(Path(draft.source))
        except OSError:
            return True
        return now["size"] != draft.source_size or now["mtime"] != draft.source_mtime

    def users(self, draft: Draft, registry) -> list[str]:
        """Ids of the steps that used a file of this draft as input."""
        prefix = self.relative(draft) + "/"
        return sorted(s.id for s in registry.steps.values()
                      if any(str(f.get("rel", "")).startswith(prefix) for f in s.input_files))

    # ---- changing
    def _writable(self) -> None:
        if self.ws.read_only:
            raise DraftError("This workspace is open read-only.")

    def create(self, key: str, name: str, source: str | Path, source_step: str = "") -> Draft:
        """Copy `source` into a new draft."""
        self._writable()
        if (err := check_name(name)):
            raise DraftError(err)
        if any(d.name.lower() == name.lower() for d in self.list(key)):
            raise DraftError(f"A draft called '{name}' already exists for this origin.")
        src = Path(source)
        if not src.is_file():
            raise DraftError(f"File not found: {src}")
        folder = self._source_dir(key) / name
        try:
            folder.mkdir(parents=True, exist_ok=False)
            shutil.copy2(src, folder / src.name)
            self._write(folder, src, source_step)
        except OSError as e:
            shutil.rmtree(folder, ignore_errors=True)
            raise DraftError(f"Cannot create the draft: {e}") from e
        return self._read(folder)

    @staticmethod
    def _write(folder: Path, src: Path, source_step: str, created_at: str = "") -> None:
        stamp = _stamp(src)
        data = {"file": src.name, "source": str(src.resolve()), "source_step": source_step,
                "created_at": created_at or _now(),
                "source_size": stamp["size"], "source_mtime": stamp["mtime"]}
        tmp = folder / (DRAFT_FILE + ".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(tmp, folder / DRAFT_FILE)

    def restart(self, draft: Draft) -> Draft:
        """Copy the original again. The copy being replaced is kept in backup/ with a time tag."""
        self._writable()
        src = Path(draft.source)
        if not src.is_file():
            raise DraftError(f"The original is not found: {src}")
        try:
            if draft.path.is_file():
                back = draft.folder / BACKUP_DIR
                back.mkdir(exist_ok=True)
                tag = datetime.now().strftime("%Y%m%d-%H%M%S")
                target = back / f"{draft.path.stem}-{tag}{draft.path.suffix}"
                n = 1
                while target.exists():
                    n += 1
                    target = back / f"{draft.path.stem}-{tag}-{n}{draft.path.suffix}"
                os.replace(draft.path, target)
            shutil.copy2(src, draft.path)
            self._write(draft.folder, src, draft.source_step, draft.created_at)
        except OSError as e:
            raise DraftError(f"Cannot restart the draft: {e}") from e
        return self._read(draft.folder)

    def delete(self, draft: Draft) -> None:
        self._writable()
        if self.root not in draft.folder.parents:
            raise DraftError("Not a draft of this workspace.")
        try:
            shutil.rmtree(draft.folder)
        except OSError as e:
            raise DraftError(f"Cannot delete the draft: {e}") from e
        parent = draft.folder.parent
        try:
            parent.rmdir()                       # the origin folder, when it is now empty
        except OSError:
            pass
