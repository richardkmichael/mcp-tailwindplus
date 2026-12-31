import glob
import hashlib
import json
import logging
import math
import multiprocessing
import os
import queue
import re
import sqlite3
import tempfile
import threading
import time
from array import array
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from contextlib import contextmanager
from dataclasses import dataclass
from enum import Enum
from multiprocessing.connection import Connection
from multiprocessing.process import BaseProcess
from pathlib import Path
from typing import Annotated, BinaryIO, NamedTuple

try:
    import fcntl
except ImportError:  # Windows
    import msvcrt

    fcntl = None
from packaging.version import Version
from platformdirs import user_cache_dir

from .component_structure import extract_structure
from .component_text import extract_parts_and_prose

logger = logging.getLogger(__name__)

_CACHE_FILE_PREFIX = "tailwindplus_components_cache_"

# Bump when the cache's tables change, so caches built by older code are rebuilt.
CACHE_FORMAT = "4"

MAX_SEARCH_RESULTS = 50

# The least share of a component that code must have to contain it. In files made
# of several edited components, a lower share finds few more of them and
# more that are not there; a higher one misses many.
MIN_COMPONENT_COVERAGE = 0.15

# Far more words than any description of a component needs. Each word adds a
# prefix match to the full-text query, whose time grows faster than the number
# of words, so the cap keeps a long search term from running for minutes.
MAX_SEARCH_WORDS = 32

# Most components' prose is shorter; the cap keeps a few long pages, such as a
# full-year calendar, from dominating search results.
MAX_RESULT_PROSE_CHARS = 1500

# bm25 weights for the search index columns: full_name, parts,
# description, prose.
_SEARCH_COLUMN_WEIGHTS = (10.0, 5.0, 2.0, 1.0)

# Separates prose fragments and parts in the search index.
_TEXT_SEPARATOR = "\n"

# Read-only connections to an open cache, each lent to one call at a time.
# Calls take milliseconds, so a few serve FastMCP's worker threads.
_READ_CONNECTIONS = 4

# Snippet ids in the structure index are packed as unsigned 32-bit integers, in
# the machine's byte order; caches are built and read on the same machine.
_SNIPPET_ID_TYPECODE = "I"

# Below this many snippets, parsing their code takes less time than starting
# worker processes to parse it.
_PARALLEL_PARSING_MIN_SNIPPETS = 1000

# On Windows, a process pool takes at most 61 workers; the limit is applied on
# every platform.
_MAX_WORKERS = 61

# On Windows, a server waiting for another's build lock retries it this often.
_LOCK_RETRY_SECONDS = 0.1

# On Windows, a file operation that fails for a file in use is retried this
# often, for this long; other programs hold files open for a moment.
_FILE_IN_USE_RETRY_INTERVAL_SECONDS = 0.05
_FILE_IN_USE_RETRY_SECONDS = 2.0

# Opening a cache is tried this often when another server removes the cache
# first, or the data file changes meanwhile; both take effect in moments.
_OPEN_ATTEMPTS = 5

# A lock file found removed is locked again at most this often, in case a
# filesystem never reports the same file twice.
_LOCK_ATTEMPTS = 100

# Marks the matched terms of a description in search queries.
_MATCH_START, _MATCH_END = "\x02", "\x03"


class Framework(Enum):
    HTML = "html"
    REACT = "react"
    VUE = "vue"


class Language(Enum):
    HTML = "html"
    JSX = "jsx"


class TailwindVersion(Enum):
    V3 = "3"
    V4 = "4"


class Mode(Enum):
    LIGHT = "light"
    DARK = "dark"
    SYSTEM = "system"
    NONE = "none"

    @classmethod
    def _missing_(cls, value):
        # Handle Python None by mapping to Mode.NONE
        if value is None:
            return cls.NONE
        return None


@dataclass
class Component:
    version: str
    full_name: str
    name: str
    code: str
    framework: Framework
    language: Language
    tailwind_version: TailwindVersion
    mode: Mode
    supportsDarkMode: bool

    @classmethod
    def from_snippet(
        cls, snippet_data: dict, version: str, full_name: str
    ) -> "Component":
        """Create Component from raw snippet data."""
        name = full_name.split(".")[-1]
        framework = Framework(snippet_data["framework"])
        language = Language(snippet_data["language"])
        mode = Mode(snippet_data["mode"])
        tailwind_version = TailwindVersion(str(snippet_data["tailwind_version"]))

        return cls(
            version=version,
            full_name=full_name,
            name=name,
            code=snippet_data["code"],
            framework=framework,
            language=language,
            tailwind_version=tailwind_version,
            mode=mode,
            supportsDarkMode=bool(snippet_data["supports_dark_mode"]),
        )


@dataclass
class SearchResult:
    """A component matching a search, with the text that describes it."""

    full_name: str
    prose: list[str]
    parts: list[str]
    # The component's subcategory description, only when it matched the search
    # and this is the subcategory's first result.
    description: str | None


@dataclass
class CodeMatch:
    """A component variant that code may have been copied from."""

    full_name: str
    tailwind_version: TailwindVersion
    mode: Mode
    # From 0 to 1; 1 is code with exactly the component's classes and elements.
    similarity: float


@dataclass
class ContainedComponent:
    """A component variant found in code that may hold several."""

    full_name: str
    tailwind_version: TailwindVersion
    mode: Mode
    # From 0 to 1, the share of the component's classes and elements found in
    # the code, leaving out those of the components found before it.
    coverage: float


class ComponentNotFoundError(Exception):
    """Raised when a component is not found by its name."""

    def __init__(self, component_name: str, suggestions: list[str] | None = None):
        self.component_name = component_name
        self.suggestions = suggestions or []

        # Create a helpful error message
        message = f"Component `{component_name}` not found."

        if self.suggestions:
            quoted_suggestions = [f"`{suggestion}`" for suggestion in self.suggestions]
            message += f" Did you mean one of: {', '.join(quoted_suggestions)}?"

        super().__init__(message)


class DataFileMissingError(Exception):
    """Raised by calls made while there is no data file yet."""


class _DataFileVersion(NamedTuple):
    """A version of a data file: a change to the file, or to a symbolic link
    in its path, makes another."""

    path: str
    size: int
    mtime_ns: int

    @classmethod
    def of(cls, data_file: str) -> "_DataFileVersion":
        """Return a data file's current version, raising OSError if it cannot
        be read.

        The path is resolved, so that each spelling of it names the same file:
        through a symbolic link and, on Windows, with a short name.
        """
        path = os.path.realpath(data_file)
        stat = os.stat(path)
        return cls(path, stat.st_size, stat.st_mtime_ns)


class _OpenCache:
    """A cache open for reading: its connections, metadata and component names.

    A cache file never changes once built, so everything read from one open
    cache is consistent. Its connections close when nothing refers to it any
    more, so a call that keeps a reference can finish on a cache the server
    has moved on from.
    """

    def __init__(self, path: str) -> None:
        self._connections: list[sqlite3.Connection] = []
        self._idle_connections: queue.SimpleQueue[sqlite3.Connection] = (
            queue.SimpleQueue()
        )
        for _ in range(_READ_CONNECTIONS):
            db = TailwindPlus._connect_readonly(path)
            self._connections.append(db)
            self._idle_connections.put(db)

        with self.reading() as db:
            rows = db.execute("SELECT key, value FROM metadata").fetchall()
            name_rows = db.execute("SELECT DISTINCT full_name FROM snippets").fetchall()
        metadata = {row["key"]: row["value"] for row in rows}
        self.version = metadata["version"]
        self.downloaded_at = metadata["downloaded_at"]
        self.component_count = int(metadata["component_count"])
        self.download_duration = metadata["download_duration"]
        self.downloader_version = metadata["downloader_version"]
        self.component_names = {row["full_name"] for row in name_rows}

    @contextmanager
    def reading(self) -> Iterator[sqlite3.Connection]:
        """Lend the caller one of the cache's read-only connections.

        FastMCP runs tool calls in worker threads. The sqlite3 module reuses a
        connection's prepared statements, so calls sharing a connection at once
        can step the same statement and return each other's rows; each call
        borrows a connection of its own, waiting if all are lent. The
        connections are opened once, so their number stays fixed however many
        threads call, and on POSIX they keep reading the cache file they opened
        even if another server removes it. Windows removes no file that is
        open.
        """
        db = self._idle_connections.get()
        try:
            yield db
        finally:
            self._idle_connections.put(db)

    def close(self) -> None:
        for db in self._connections:
            db.close()

    def __del__(self) -> None:
        self.close()

    def snippet(
        self,
        full_name: str,
        framework: Framework,
        tailwind_version: TailwindVersion,
        mode: Mode,
    ) -> dict | None:
        """Retrieve a single snippet."""
        with self.reading() as db:
            row = db.execute(
                """
                SELECT snippets.*, previews.html AS preview
                FROM snippets JOIN previews ON previews.id = snippets.preview_id
                WHERE full_name=? AND framework=? AND tailwind_version=? AND mode=?
                """,
                (full_name, framework.value, tailwind_version.value, mode.value),
            ).fetchone()
        return dict(row) if row else None

    def suggestions_for_component_name(
        self, name: str, *, max_suggestions: int | None = None
    ) -> list[str]:
        """Generate component name suggestions based on partial matches."""
        name_parts = name.lower().split(".")

        suggestions = [
            comp_name
            for comp_name in self.component_names
            if any(part in comp_name.lower() for part in name_parts)
        ]

        return suggestions if max_suggestions is None else suggestions[:max_suggestions]

    def known_tokens(
        self, tokens: Iterable[str], framework: Framework
    ) -> list[tuple[float, array]]:
        """Return the weight and snippet ids of each token some snippet of the
        framework has."""
        with self.reading() as db:
            rows = db.execute(
                """
                SELECT weight, snippet_ids FROM structure_tokens
                WHERE framework = ? AND token IN (SELECT value FROM json_each(?))
                """,
                (framework.value, json.dumps(sorted(tokens))),
            ).fetchall()
        known_tokens = []
        for row in rows:
            snippet_ids = array(_SNIPPET_ID_TYPECODE)
            snippet_ids.frombytes(row["snippet_ids"])
            known_tokens.append((row["weight"], snippet_ids))
        return known_tokens

    def structure_snippets(self, snippet_ids: Iterable[int]) -> list[sqlite3.Row]:
        """Return the structure index's rows of the given snippets."""
        with self.reading() as db:
            return db.execute(
                """
                SELECT id, full_name, tailwind_version, mode, weight
                FROM structure_snippets
                WHERE id IN (SELECT value FROM json_each(?))
                """,
                (json.dumps(list(snippet_ids)),),
            ).fetchall()


class _BuildProcess:
    """A separate process building a cache, whose memory is returned to the
    system when it exits."""

    def __init__(self, data_file: str, cache_path: str) -> None:
        """Start the process and wait for it to report that the data file is
        valid, raising an error naming the cause if it is not."""
        context = multiprocessing.get_context("spawn")
        self._reports, report_sender = context.Pipe(duplex=False)
        # Not a daemon: a server stopping mid-build waits for the cache.
        self._process = context.Process(
            target=_build_in_process,
            args=(data_file, cache_path, report_sender),
            name="TailwindPlus cache build",
        )
        self._process.start()
        report_sender.close()
        try:
            self._receive_report()
        except Exception:
            self.join()
            raise

    def wait_until_built(self) -> None:
        """Wait for the process to report the cache built, raising an error
        naming the cause if it failed."""
        self._receive_report()

    def join(self) -> None:
        """Wait for the process to exit, which it does a while after it
        reports the cache built, as it frees its memory and stops its
        workers."""
        self._process.join()

    def _receive_report(self) -> None:
        error = _receive_build_report(self._reports, self._process)
        if error is not None:
            raise error


class TailwindPlus:
    def __init__(
        self,
        data_file: str,
        cache_dir: str | None = None,
        build_in_background: bool = False,
        missing_data_file_message: str | None = None,
    ):
        """Open the cache of a data file, building it first if it is missing.

        The data file is read and checked before building, so an unreadable
        or unsupported data file raises here. With build_in_background, the
        cache is then built by a separate process, whose memory is returned to
        the system when it exits, and methods wait for it; if the build fails,
        they raise an error naming its cause.

        When the data file changes, the next call finds it changed and starts
        moving to the cache of its new version in a thread, building it if
        needed. Calls read the previous version until then, and go on reading
        it if the new version is invalid.

        A missing data file raises here, unless missing_data_file_message is
        given. Calls then raise DataFileMissingError with that message until the
        file exists, and the first call after that waits for its cache.
        """
        self._data_file = os.path.abspath(data_file)
        self._cache_dir = cache_dir or user_cache_dir("mcp-tailwindplus")
        self._build_in_background = build_in_background
        self._cache: _OpenCache | None = None
        self._data_file_version: _DataFileVersion | None = None
        self._error: Exception | None = None
        self._closed = False
        # Set once the first cache is open or its build has failed.
        self._opened = threading.Event()
        self._open_callbacks: list[Callable[[], None]] = []
        self._opening_thread: threading.Thread | None = None
        # Guards the attributes above against changes in several threads.
        self._lock = threading.Lock()

        if missing_data_file_message and not os.path.exists(self._data_file):
            self._error = DataFileMissingError(missing_data_file_message)
            self._opened.set()
            return

        for attempts_left in reversed(range(_OPEN_ATTEMPTS)):
            # The latest version opened, being opened, or found invalid.
            self._data_file_version = version = _DataFileVersion.of(self._data_file)
            try:
                self._open_first(version)
                return
            except Exception as error:
                if not attempts_left or not self._may_open_now(version, error):
                    raise

    def _open_first(self, version: _DataFileVersion) -> None:
        """Open the first cache, or start opening it once a build process
        reports the data file valid."""
        cache_path = self._get_cache_path(version, self._cache_dir)
        if self._cache_is_usable(cache_path):
            self._use(_OpenCache(cache_path))
        elif self._build_in_background:
            self._start_opening(version, _BuildProcess(version.path, cache_path))
        else:
            self._builder(cache_path)._build(version.path)
            self._use(_OpenCache(cache_path))
            self._remove_old_caches(cache_path)

    def _may_open_now(self, version: _DataFileVersion, error: Exception) -> bool:
        """Check if opening a data file version failed for a cause that may be
        gone: another server removed its cache first, or the data file changed
        meanwhile."""
        if isinstance(error, sqlite3.OperationalError):
            return True
        try:
            return _DataFileVersion.of(self._data_file) != version
        except OSError:
            return False

    @classmethod
    def _builder(cls, cache_path: str) -> "TailwindPlus":
        """Return an instance that only builds the cache at a path."""
        builder = cls.__new__(cls)
        builder._cache_path = cache_path
        builder._build_db = None
        return builder

    def _build(
        self, data_file: str, on_data_read: Callable[[], None] = lambda: None
    ) -> None:
        """Build the cache from the data file, calling on_data_read once the
        file is read and checked, unless another server built the cache while
        this one waited for the lock.

        The lock is taken before the file is read, so servers starting at once
        read the file only once.
        """
        with _build_lock(self._cache_path):
            if self._cache_is_usable(self._cache_path):
                return
            raw_data = self._read_data_file(data_file)
            version = _DataFileVersion.of(data_file)
            cache_dir = os.path.dirname(self._cache_path)
            if self._get_cache_path(version, cache_dir) != self._cache_path:
                # What was read is not the version the cache is named for.
                raise RuntimeError("The data file changed while it was read")
            on_data_read()
            self._build_cache(data_file, raw_data)

    def _start_opening(
        self, version: _DataFileVersion, build: _BuildProcess | None = None
    ) -> None:
        """Start a thread that opens the cache of a data file version."""
        # Not a daemon: a server stopping mid-build waits for the cache.
        thread = threading.Thread(
            target=self._open_version,
            args=(version, build),
            name="TailwindPlus cache opening",
        )
        thread.start()
        self._opening_thread = thread

    def _open_version(
        self, version: _DataFileVersion, build: _BuildProcess | None
    ) -> None:
        """Open the cache of a data file version, waiting for its build if one
        was started and building it if it is missing, and make it the one
        calls read.

        A failure is logged and kept for calls to report, unless it may be gone
        when tried again.
        """
        builds = [] if build is None else [build]
        for attempts_left in reversed(range(_OPEN_ATTEMPTS)):
            cache_path = self._get_cache_path(version, self._cache_dir)
            try:
                if build is None and not self._cache_is_usable(cache_path):
                    if self._build_in_background:
                        build = _BuildProcess(version.path, cache_path)
                        builds.append(build)
                    else:
                        self._builder(cache_path)._build(version.path)
                if build is not None:
                    build.wait_until_built()
                self._use(_OpenCache(cache_path))
                self._remove_old_caches(cache_path, wait_for_readers=True)
                break
            except Exception as error:
                build = None
                if attempts_left and self._may_open_now(version, error):
                    try:
                        version = _DataFileVersion.of(self._data_file)
                    except OSError:
                        pass
                    with self._lock:
                        self._data_file_version = version
                    continue
                logger.error(
                    "The TailwindPlus cache could not be built%s: %s",
                    "" if self._cache is None else "; still serving the previous data",
                    error,
                )
                with self._lock:
                    self._error = error
                    self._opened.set()
                break
        for build in builds:
            build.join()

    def _use(self, cache: _OpenCache) -> None:
        """Make a cache the one calls read, then run the callbacks waiting for
        the first to open. The previous one closes once no call reads it."""
        with self._lock:
            self._opened.set()
            if self._closed:
                cache.close()
                return
            self._cache = cache
            self._error = None
            callbacks, self._open_callbacks = self._open_callbacks, []
        for callback in callbacks:
            # The cache is open; a failing callback must not fail its opening.
            try:
                callback()
            except Exception:
                logger.exception("A function called when the cache opened failed")

    def call_when_open(self, callback: Callable[[], None]) -> None:
        """Call a function once a cache is open: now, if one is, or in the
        thread that opens it. If none can be opened, it is not called."""
        with self._lock:
            if self._cache is None:
                self._open_callbacks.append(callback)
                return
        callback()

    def _current_cache(self) -> _OpenCache:
        """Return the cache to read, waiting for the first to be built and
        raising if its build failed.

        A call must make all its reads from the one cache returned: the next
        may be of another version of the data file, whose rows have other ids.
        """
        self._opened.wait()
        self._open_changed_data_file()
        # Without a previous version to read, a changed data file is waited for.
        self._opened.wait()
        with self._lock:
            cache, error = self._cache, self._error
        if cache is not None:
            return cache
        if error is None:
            raise RuntimeError("The TailwindPlus cache is closed")
        if isinstance(error, DataFileMissingError):
            raise DataFileMissingError(str(error))
        raise RuntimeError(
            f"The TailwindPlus cache could not be built: {error}"
        ) from error

    def _open_changed_data_file(self) -> None:
        """Start opening the cache of the data file's current version, if the
        file has changed and no other version is still being opened.

        This reads the data file's status on every call, which takes
        microseconds on a local disk, but as long as the filesystem does on a
        network one.
        """
        try:
            version = _DataFileVersion.of(self._data_file)
        except OSError:
            # Gone, or being replaced: there is nothing to move to.
            return
        with self._lock:
            if (
                version == self._data_file_version
                or self._closed
                or (self._opening_thread and self._opening_thread.is_alive())
            ):
                return
            try:
                self._start_opening(version)
            except RuntimeError as error:
                # No thread can be started now; the next call tries again.
                logger.warning("The changed data file is not opened yet: %s", error)
                return
            self._data_file_version = version
            if self._cache is None:
                # The thread sets it with the lock held, so not before this.
                self._opened.clear()

    def missing_data_file_message(self) -> str | None:
        """Return the message given for a missing data file, until the file
        exists, and start opening the file once it does."""
        self._open_changed_data_file()
        with self._lock:
            if self._opened.is_set() and isinstance(self._error, DataFileMissingError):
                return str(self._error)
        return None

    @property
    def version(self) -> str:
        """The version of the TailwindPlus data."""
        return self._current_cache().version

    def close(self) -> None:
        """Close the cache, waiting for one being opened."""
        # An instance that only builds, or whose construction failed early, has
        # nothing to close.
        if not hasattr(self, "_lock"):
            return
        with self._lock:
            self._closed = True
            cache, thread = self._cache, self._opening_thread
        if thread is not None and thread is not threading.current_thread():
            thread.join()
        if cache is not None:
            cache.close()

    def __enter__(self) -> "TailwindPlus":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    def __del__(self) -> None:
        self.close()

    @staticmethod
    def _connect_readonly(cache_path: str) -> sqlite3.Connection:
        """Open the cache database read-only so any write raises instead of proceeding.

        The connections are lent to one call at a time, from any thread (see
        _OpenCache.reading); opening read-only makes the read-only assumption explicit
        and enforced.
        """
        uri = Path(cache_path).absolute().as_uri()
        if not uri.startswith("file:///"):
            # A Windows UNC path, as file://server/share/...; SQLite rejects a
            # URI naming a host, and reads a path beginning with two slashes
            # as a UNC path.
            uri = f"file:////{uri.removeprefix('file://')}"
        uri = f"{uri}?mode=ro"
        db = sqlite3.connect(uri, uri=True, check_same_thread=False)
        db.row_factory = sqlite3.Row
        return db

    @staticmethod
    def _get_cache_path(version: _DataFileVersion, cache_dir: str) -> str:
        """Compute the path of the cache of a data file version.

        Each version, and each cache format, has a cache file of its own, so a
        cache that another server may have open is never replaced, which
        Windows does not allow.
        """
        # Lowercased on Windows, where paths in other letter case usually name
        # the same file. On macOS, whose filesystems usually ignore letter case
        # too, spellings differing only in letter case name separate caches.
        path = os.path.normcase(version.path)
        name = "\0".join((CACHE_FORMAT, path, str(version.size), str(version.mtime_ns)))
        name_hash = hashlib.sha256(name.encode()).hexdigest()[:16]
        return os.path.join(cache_dir, f"{_CACHE_FILE_PREFIX}{name_hash}.db")

    @classmethod
    def _remove_old_caches(
        cls, cache_path: str, wait_for_readers: bool = False
    ) -> None:
        """Remove the files of the other caches beside a cache, except caches
        of the current version of their data file and caches being built.

        The caches removed are of data files that have changed or are gone, or
        were built by another version of this server. Files that builds left
        behind when they failed or were killed are removed too.

        Windows removes no file that is open, so there a cache another server
        reads is kept, and that server removes it once it has moved on. With
        wait_for_readers, a removal that fails is retried for a moment, so calls
        still reading the cache this server has moved on from can finish.
        """
        try:
            cls._remove_old_cache_files(cache_path, wait_for_readers)
        except OSError as error:
            # The cache is open; failing to tidy up must not fail its opening.
            logger.warning("Old caches could not be removed: %s", error)

    @classmethod
    def _remove_old_cache_files(cls, cache_path: str, wait_for_readers: bool) -> None:
        cache_dir = os.path.dirname(cache_path)
        other_cache_paths = {
            os.path.join(cache_dir, f"{file_name.partition('.db')[0]}.db")
            for file_name in os.listdir(cache_dir)
            if file_name.startswith(_CACHE_FILE_PREFIX) and ".db" in file_name
        } - {cache_path}
        for other_cache_path in sorted(other_cache_paths):
            with _build_lock(other_cache_path, wait=False) as locked:
                # Checked with the lock held, so a cache another server has
                # just built is not removed.
                if not locked or cls._cache_is_current(other_cache_path):
                    continue
                was_built = os.path.exists(other_cache_path)
                if was_built and wait_for_readers:
                    try:
                        _retry_while_in_use(
                            lambda path=other_cache_path: os.remove(path)
                        )
                    except OSError:
                        pass
                _remove_files(
                    other_cache_path,
                    *glob.glob(f"{glob.escape(other_cache_path)}.*.building"),
                )
                if fcntl is not None:
                    _remove_files(f"{other_cache_path}.lock")
            if fcntl is None:
                # Only once it is closed. A server that has opened it to take
                # the lock keeps it from being removed.
                _remove_files(f"{other_cache_path}.lock")
            if os.path.exists(other_cache_path):
                logger.info(
                    "Old cache %s could not be removed; it is removed later",
                    other_cache_path,
                )
            elif was_built:
                logger.info("Removed old cache %s", other_cache_path)

    @classmethod
    def _cache_is_current(cls, cache_path: str) -> bool:
        """Check if a cache is of the current version of its data file."""
        data_file = cls._cache_data_file(cache_path)
        if data_file is None:
            return False
        try:
            version = _DataFileVersion.of(data_file)
        except OSError:
            return False
        return cls._get_cache_path(version, os.path.dirname(cache_path)) == cache_path

    @staticmethod
    def _cache_data_file(cache_path: str) -> str | None:
        """Return the data file a cache was built from, or None when the cache
        cannot be read."""
        try:
            db = TailwindPlus._connect_readonly(cache_path)
        except sqlite3.DatabaseError:
            return None
        try:
            row = db.execute(
                "SELECT value FROM metadata WHERE key = 'source_file'"
            ).fetchone()
            return row["value"] if row else None
        except sqlite3.DatabaseError:
            return None
        finally:
            db.close()

    @classmethod
    def _cache_is_usable(cls, cache_path: str) -> bool:
        """Check if a cache is built and can be read."""
        return os.path.exists(cache_path) and (
            cls._cache_data_file(cache_path) is not None
        )

    @staticmethod
    def _read_data_file(data_file: str) -> dict:
        """Parse the data file, checking that its downloader version is
        supported."""
        raw_data = json.loads(Path(data_file).read_bytes())
        downloader_version = raw_data["downloader_version"]
        if Version(downloader_version) < Version("3.0.0-rc1"):
            raise ValueError(
                f"TailwindPlus data requires downloader version >= 3.0.0-rc1 for mode support. "
                f"Found version {downloader_version}. Please regenerate the data file with a newer downloader version."
            )
        return raw_data

    def _build_cache(self, data_file: str, raw_data: dict) -> None:
        """Build the SQLite cache from the parsed data file."""
        cache_path = self._cache_path
        # Build into a new file renamed to the cache only once complete, so an
        # interrupted build never leaves a partial cache in its place. That
        # also makes the journal and syncing to disk unnecessary while building.
        # A killed build leaves its file behind; the build lock is held, so no
        # other build is writing such files and they can be removed.
        for stale_build_path in glob.glob(f"{glob.escape(cache_path)}.*.building"):
            try:
                os.remove(stale_build_path)
            except OSError:
                pass
        build_fd, build_path = tempfile.mkstemp(
            dir=os.path.dirname(cache_path),
            prefix=f"{os.path.basename(cache_path)}.",
            suffix=".building",
        )
        os.close(build_fd)
        self._build_db = sqlite3.connect(build_path)
        try:
            self._build_db.row_factory = sqlite3.Row
            # Large pages cut the writes of the build's large rows of code and
            # previews by more than half, for a cache about 8% larger.
            self._build_db.execute("PRAGMA page_size = 65536")
            self._build_db.execute("PRAGMA journal_mode = OFF")
            self._build_db.execute("PRAGMA synchronous = OFF")
            self._create_tables()
            # Data from downloaders before 4.0.0 has no descriptions.
            self._populate_db(
                raw_data["tailwindplus"], raw_data.get("descriptions", {})
            )
            self._store_metadata(data_file, raw_data)
            self._build_db.commit()
            self._build_db.close()
            # Without the journal or syncing, the file's pages may reach the
            # disk after the rename does; a crash in between would leave a cache
            # with its metadata but not all its pages. Windows syncs a file
            # only through a handle open for writing.
            with _retry_while_in_use(lambda: open(build_path, "r+b")) as build_file:
                _sync_to_disk(build_file)
            _retry_while_in_use(lambda: os.replace(build_path, cache_path))
        except BaseException:
            self._build_db.close()
            # A build file still in use is removed by the next build, so its
            # error does not replace the build's.
            try:
                os.remove(build_path)
            except OSError:
                pass
            raise
        finally:
            # All further access is reads, through read-only connections.
            self._build_db = None

    def _create_tables(self) -> None:
        """Create the SQLite tables."""
        self._build_db.execute(
            """
            CREATE TABLE IF NOT EXISTS metadata (
                key TEXT PRIMARY KEY,
                value TEXT
            )
            """
        )
        # A component's frameworks share its previews, so each distinct preview
        # is stored once.
        self._build_db.execute(
            """
            CREATE TABLE IF NOT EXISTS previews (
                id INTEGER PRIMARY KEY,
                html TEXT NOT NULL
            )
            """
        )
        self._build_db.execute(
            """
            CREATE TABLE IF NOT EXISTS snippets (
                full_name TEXT NOT NULL,
                framework TEXT NOT NULL,
                tailwind_version TEXT NOT NULL,
                mode TEXT NOT NULL,
                language TEXT NOT NULL,
                code TEXT NOT NULL,
                preview_id INTEGER NOT NULL REFERENCES previews (id),
                supports_dark_mode INTEGER NOT NULL,
                PRIMARY KEY (full_name, framework, tailwind_version, mode)
            )
            """
        )
        # The structure index: each snippet with the summed weight of its
        # structure tokens, and each token with its weight per framework and the
        # snippets having it. Snippet rows hold code and previews, so the index
        # has its own narrow snippet table to keep matching fast.
        self._build_db.execute(
            """
            CREATE TABLE IF NOT EXISTS structure_snippets (
                id INTEGER PRIMARY KEY,
                full_name TEXT NOT NULL,
                framework TEXT NOT NULL,
                tailwind_version TEXT NOT NULL,
                mode TEXT NOT NULL,
                weight REAL NOT NULL
            )
            """
        )
        self._build_db.execute(
            """
            CREATE TABLE IF NOT EXISTS structure_tokens (
                id INTEGER PRIMARY KEY,
                framework TEXT NOT NULL,
                token TEXT NOT NULL,
                weight REAL NOT NULL,
                -- The ids of the snippets having the token, packed as
                -- _SNIPPET_ID_TYPECODE array items: one row per token, instead
                -- of one per token of each snippet, keeps the build's writes few.
                snippet_ids BLOB NOT NULL,
                UNIQUE (framework, token)
            )
            """
        )
        # One row per component. The porter tokenizer stems words, so "dropdowns"
        # matches "dropdown".
        self._build_db.execute(
            """
            CREATE VIRTUAL TABLE IF NOT EXISTS component_search USING fts5(
                full_name, parts, description, prose,
                tokenize = 'porter unicode61'
            )
            """
        )

    def _populate_db(self, tailwindplus_data: dict, descriptions: dict) -> None:
        """Insert snippets into the DB, and index each component for search and
        each snippet by its structure.

        Code is parsed for searchable text and structure, in worker processes
        when there is much of it, while the snippets are written.
        """
        components = list(_components(tailwindplus_data))
        snippets = [
            (full_name, snippet)
            for full_name, component_snippets in components
            for snippet in component_snippets
        ]
        with _worker_pool(len(snippets)) as pool:
            texts = _Mapped(
                extract_parts_and_prose,
                [
                    _text_code(component_snippets)
                    for _, component_snippets in components
                ],
                pool,
            )
            structures = _Mapped(
                extract_structure,
                [
                    (snippet["code"], snippet["language"] == Language.JSX.value)
                    for _, snippet in snippets
                ],
                pool,
            )

            preview_ids: dict[str, int] = {}
            for full_name, snippet in snippets:
                preview_id = preview_ids.get(snippet["preview"])
                if preview_id is None:
                    preview_id = self._build_db.execute(
                        "INSERT INTO previews (html) VALUES (?)",
                        (snippet["preview"],),
                    ).lastrowid
                    preview_ids[snippet["preview"]] = preview_id

                self._build_db.execute(
                    """
                    INSERT INTO snippets
                        (full_name, framework, tailwind_version, mode,
                         language, code, preview_id, supports_dark_mode)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        full_name,
                        *_variant(snippet),
                        snippet["language"],
                        snippet["code"],
                        preview_id,
                        1 if snippet["supportsDarkMode"] else 0,
                    ),
                )

            for (full_name, _), (parts, prose) in zip(
                components, texts.results(), strict=True
            ):
                self._index_component(full_name, parts, prose, descriptions)

            # Index each snippet's tokens as the workers return them.
            self._index_structure(
                (full_name, *_variant(snippet), tokens)
                for (full_name, snippet), tokens in zip(
                    snippets, structures.iter_results(), strict=True
                )
            )

    def _index_component(
        self, full_name: str, parts: list[str], prose: list[str], descriptions: dict
    ) -> None:
        """Add a component's parts, prose and description to the search index.

        The description is the subcategory's description and introduction.
        Product descriptions are left out: they list examples for the whole
        product, so they would match nearly every component.
        """
        subcategory = ".".join(full_name.split(".")[:3])
        subcategory_text = descriptions.get("subcategories", {}).get(subcategory, {})
        description = " ".join(
            text
            for text in (
                subcategory_text.get("description"),
                subcategory_text.get("introduction"),
            )
            if text
        )

        self._build_db.execute(
            """
            INSERT INTO component_search (full_name, parts, description, prose)
            VALUES (?, ?, ?, ?)
            """,
            (
                full_name,
                _TEXT_SEPARATOR.join(parts),
                description,
                _TEXT_SEPARATOR.join(prose),
            ),
        )

    def _index_structure(
        self, snippets: Iterable[tuple[str, str, str, str, frozenset[str]]]
    ) -> None:
        """Store each snippet's structure tokens, weighted by rarity, given
        each snippet's full name, framework, Tailwind version, mode and tokens.

        Given N snippets of a framework, n of which have a token, the token
        weighs log(1 + N / n), so tokens nearly every snippet has, such as
        `class:flex`, count for little, and a token every snippet has still
        counts.
        """
        snippet_rows, snippet_tokens = [], []
        snippet_ids_by_token: dict[str, dict[str, array]] = {}
        for full_name, framework, tailwind_version, mode, tokens in snippets:
            snippet_id = len(snippet_rows) + 1
            snippet_rows.append(
                [snippet_id, full_name, framework, tailwind_version, mode]
            )
            snippet_tokens.append(tokens)
            framework_snippet_ids = snippet_ids_by_token.setdefault(framework, {})
            for token in tokens:
                snippet_ids = framework_snippet_ids.get(token)
                if snippet_ids is None:
                    snippet_ids = framework_snippet_ids[token] = array(
                        _SNIPPET_ID_TYPECODE
                    )
                snippet_ids.append(snippet_id)

        snippet_counts = Counter(row[2] for row in snippet_rows)
        weights = {
            framework: {
                token: math.log(1 + snippet_counts[framework] / len(snippet_ids))
                for token, snippet_ids in framework_snippet_ids.items()
            }
            for framework, framework_snippet_ids in snippet_ids_by_token.items()
        }
        for row, tokens in zip(snippet_rows, snippet_tokens, strict=True):
            framework_weights = weights[row[2]]
            row.append(sum(framework_weights[token] for token in tokens))

        self._build_db.executemany(
            "INSERT INTO structure_tokens (framework, token, weight, snippet_ids) "
            "VALUES (?, ?, ?, ?)",
            (
                (framework, token, weights[framework][token], snippet_ids.tobytes())
                for framework, framework_snippet_ids in snippet_ids_by_token.items()
                for token, snippet_ids in framework_snippet_ids.items()
            ),
        )
        self._build_db.executemany(
            """
            INSERT INTO structure_snippets
                (id, full_name, framework, tailwind_version, mode, weight)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            snippet_rows,
        )

    def _store_metadata(self, data_file: str, raw_data: dict) -> None:
        """Store metadata in the DB."""
        metadata = {
            "cache_format": CACHE_FORMAT,
            # Resolved, so the cache is recognized as this file's after a link
            # to the file changes.
            "source_file": os.path.realpath(data_file),
            "version": raw_data["version"],
            "downloaded_at": raw_data["downloaded_at"],
            "component_count": str(raw_data["component_count"]),
            "download_duration": raw_data["download_duration"],
            "downloader_version": raw_data["downloader_version"],
        }
        for key, value in metadata.items():
            self._build_db.execute(
                "INSERT OR REPLACE INTO metadata (key, value) VALUES (?, ?)",
                (key, value),
            )

    @staticmethod
    def modes_for_product(product: str) -> list[Mode]:
        """Return the modes the components of a product support.

        Application UI and Marketing components support 'light', 'dark', and
        'system'; eCommerce components support only 'none'.
        """
        if product == "Ecommerce":
            return [Mode.NONE]
        return [Mode.LIGHT, Mode.DARK, Mode.SYSTEM]

    @classmethod
    def _validate_mode_for_component(cls, full_name: str, mode: Mode) -> None:
        """Validate that the mode matches the component's product."""
        product = full_name.split(".", 1)[0]
        if mode in cls.modes_for_product(product):
            return
        if mode != Mode.NONE:
            raise ValueError(
                f"eCommerce component '{full_name}' must use mode='none'. Got mode='{mode.value}'. eCommerce components only support mode='none'."
            )
        raise ValueError(
            f"Component '{full_name}' cannot use mode='none'. Got mode='{mode.value}'. Application UI and Marketing components support modes: 'light', 'dark', 'system'."
        )

    def _get_validated_snippet(
        self,
        cache: _OpenCache,
        full_name: str,
        framework: Framework,
        tailwind_version: TailwindVersion,
        mode: Mode,
    ) -> dict:
        """Validate the mode and fetch the snippet.

        Raises ComponentNotFoundError with up to 5 suggested component names if
        the component is not found.
        """
        self._validate_mode_for_component(full_name, mode)

        snippet = cache.snippet(full_name, framework, tailwind_version, mode)

        if snippet is None:
            suggestions = cache.suggestions_for_component_name(
                full_name, max_suggestions=5
            )
            raise ComponentNotFoundError(full_name, suggestions)

        return snippet

    def list_tailwindplus_information(self) -> dict[str, str | int]:
        """Get TailwindPlus metadata information including version, download date, component count, etc."""
        cache = self._current_cache()
        information = {
            "version": cache.version,
            "downloaded_at": cache.downloaded_at,
            "component_count": cache.component_count,
            "download_duration": cache.download_duration,
            "downloader_version": cache.downloader_version,
        }
        with self._lock:
            error = self._error
        if error is not None:
            information["update_error"] = (
                "The data file has changed but could not be used, so this is the "
                f"previous data: {error}"
            )
        return information

    def list_component_names(
        self,
        prefix: Annotated[
            str,
            "Leading levels of the dotted name, such as 'Application UI.Forms', to list only that branch (case-insensitive); empty lists all components",
        ] = "",
    ) -> list[str]:
        """Get the TailwindPlus component names, sorted, optionally only those
        under a branch of the dotted name.

        The prefix matches whole levels, so 'Application UI.Forms' lists
        'Application UI.Forms.Input Groups.…' but would not list a sibling
        named 'Application UI.Formsets'.
        """
        cache = self._current_cache()
        branch = prefix.strip().rstrip(".").lower()
        return sorted(
            name
            for name in cache.component_names
            if not branch
            or name.lower() == branch
            or name.lower().startswith(f"{branch}.")
        )

    def search_component_names(
        self,
        search_term: Annotated[
            str,
            "Words to search for, such as 'email input' or 'star rating' (case-insensitive; words may be partial). Icons are named by their shape, so search 'exclamation triangle' for a warning icon",
        ],
        limit: Annotated[
            int,
            f"Maximum number of results, 1 to {MAX_SEARCH_RESULTS}",
        ] = 10,
    ) -> list[SearchResult]:
        """Search components by name, visible text, named parts and subcategory
        description, best matches first.

        Components matching every word come first; when none do, components
        matching any word are returned. Repeated words are searched once, and
        only the first MAX_SEARCH_WORDS distinct words. Each result carries the
        component's
        visible prose (capped at MAX_RESULT_PROSE_CHARS) and parts. When a
        subcategory description matched, it comes with the subcategory's first
        result.
        """
        cache = self._current_cache()
        if not 1 <= limit <= MAX_SEARCH_RESULTS:
            raise ValueError(
                f"limit must be between 1 and {MAX_SEARCH_RESULTS}; got {limit}"
            )

        words = list(dict.fromkeys(re.findall(r"\w+", search_term.lower())))
        # Quote each word so FTS5 query syntax in the search term is matched as
        # text, and match it as a prefix so partial words match.
        terms = [f'"{word}"*' for word in words[:MAX_SEARCH_WORDS]]
        if not terms:
            return []

        for operator in (" AND ", " OR "):
            with cache.reading() as db:
                rows = db.execute(
                    f"""
                    SELECT
                        full_name,
                        parts,
                        prose,
                        highlight(component_search, 2, '{_MATCH_START}', '{_MATCH_END}')
                            AS description
                    FROM component_search
                    WHERE component_search MATCH ?
                    ORDER BY bm25(component_search, {", ".join(map(str, _SEARCH_COLUMN_WEIGHTS))})
                    LIMIT ?
                    """,
                    (operator.join(terms), limit),
                ).fetchall()
            if rows:
                break

        results = []
        described_subcategories = set()
        for row in rows:
            # Components of a subcategory share its description, so return it
            # only on the subcategory's first result.
            subcategory = row["full_name"].rsplit(".", 1)[0]
            description = None
            if (
                _MATCH_START in row["description"]
                and subcategory not in described_subcategories
            ):
                description = _strip_match_marks(row["description"])
                described_subcategories.add(subcategory)

            results.append(
                SearchResult(
                    full_name=row["full_name"],
                    prose=_capped_prose(_split_text(row["prose"])),
                    parts=_split_text(row["parts"]),
                    description=description,
                )
            )
        return results

    def search_components_by_code(
        self,
        code: Annotated[
            str,
            "HTML, JSX or Vue template code, such as a TailwindPlus component copied into a project and edited since, or part of one",
        ],
        framework: Annotated[
            Framework,
            "The code's framework - 'html', 'react', or 'vue'",
        ],
        limit: Annotated[
            int,
            f"Maximum number of results, 1 to {MAX_SEARCH_RESULTS}",
        ] = 5,
    ) -> list[CodeMatch]:
        """Find the components code was most likely copied from, best matches
        first, each with its closest Tailwind version and mode.

        Code and component variants are compared by their structure tokens (see
        extract_structure), weighted by rarity. A variant's similarity is the
        mean of two shares of token weight: the share of the code's tokens the
        variant has, which stays high for code copied from part of a component,
        and the share of their tokens combined that both have, which favors
        variants of the code's size.
        """
        cache = self._current_cache()
        if not 1 <= limit <= MAX_SEARCH_RESULTS:
            raise ValueError(
                f"limit must be between 1 and {MAX_SEARCH_RESULTS}; got {limit}"
            )

        tokens = extract_structure(code, jsx=framework is Framework.REACT)
        known_tokens = cache.known_tokens(tokens, framework)
        if not known_tokens:
            return []

        shared_weights: dict[int, float] = defaultdict(float)
        for weight, snippet_ids in known_tokens:
            for snippet_id in snippet_ids:
                shared_weights[snippet_id] += weight
        known_weight = sum(weight for weight, _ in known_tokens)

        with cache.reading() as db:
            (snippet_count,) = db.execute(
                "SELECT COUNT(*) FROM structure_snippets WHERE framework = ?",
                (framework.value,),
            ).fetchone()

        # A token no snippet has weighs as much as one only a single snippet has.
        unknown_weight = math.log(1 + snippet_count)
        unknown_count = len(tokens) - len(known_tokens)
        code_weight = known_weight + unknown_count * unknown_weight

        rows = cache.structure_snippets(shared_weights)

        best: dict[str, CodeMatch] = {}
        for row in rows:
            shared_weight = shared_weights[row["id"]]
            containment = shared_weight / code_weight
            jaccard = shared_weight / (code_weight + row["weight"] - shared_weight)
            similarity = (containment + jaccard) / 2
            full_name = row["full_name"]
            if full_name not in best or similarity > best[full_name].similarity:
                best[full_name] = CodeMatch(
                    full_name=full_name,
                    tailwind_version=TailwindVersion(row["tailwind_version"]),
                    mode=Mode(row["mode"]),
                    similarity=similarity,
                )

        ranked = sorted(
            best.values(), key=lambda match: (-match.similarity, match.full_name)
        )
        for match in ranked[:limit]:
            match.similarity = round(match.similarity, 3)
        return ranked[:limit]

    def find_components_in_code(
        self,
        code: Annotated[
            str,
            "HTML, JSX or Vue template code that may hold several components, such as a whole file",
        ],
        framework: Annotated[
            Framework,
            "The code's framework - 'html', 'react', or 'vue'",
        ],
    ) -> list[ContainedComponent]:
        """Find the components that code was assembled from, clearest first,
        each with its closest Tailwind version and mode.

        The component explaining most of the code is found first, its tokens are
        removed from the code, and the rest is searched again, until no
        component has MIN_COMPONENT_COVERAGE of its token weight in what is
        left. A component is ranked by the token weight it shares with the code
        times the share of its own weight that is, so neither a large component
        sharing common classes nor a tiny one wins over the one copied.
        """
        cache = self._current_cache()
        tokens = extract_structure(code, jsx=framework is Framework.REACT)
        remaining = cache.known_tokens(tokens, framework)
        snippets = {
            row["id"]: row
            for row in cache.structure_snippets(
                {
                    snippet_id
                    for _, snippet_ids in remaining
                    for snippet_id in snippet_ids
                }
            )
        }

        found: dict[str, ContainedComponent] = {}
        while remaining:
            shared_weights: dict[int, float] = defaultdict(float)
            for weight, snippet_ids in remaining:
                for snippet_id in snippet_ids:
                    shared_weights[snippet_id] += weight

            candidates = [
                (shared_weight / snippets[snippet_id]["weight"], snippet_id)
                for snippet_id, shared_weight in shared_weights.items()
                if snippets[snippet_id]["full_name"] not in found
            ]
            if not candidates:
                break
            coverage, best_id = max(
                candidates,
                # Ties go to the lowest id, so results do not vary between calls.
                key=lambda candidate: (
                    candidate[0] * shared_weights[candidate[1]],
                    -candidate[1],
                ),
            )
            if coverage < MIN_COMPONENT_COVERAGE:
                break

            snippet = snippets[best_id]
            found[snippet["full_name"]] = ContainedComponent(
                full_name=snippet["full_name"],
                tailwind_version=TailwindVersion(snippet["tailwind_version"]),
                mode=Mode(snippet["mode"]),
                coverage=round(coverage, 3),
            )
            remaining = [
                (weight, snippet_ids)
                for weight, snippet_ids in remaining
                if best_id not in snippet_ids
            ]
        return list(found.values())

    def component_name_levels(self, parent_levels: list[str]) -> list[str]:
        """Return the distinct name levels directly below the given parent levels.

        With no parent levels, return the products. For example, the parent levels
        ['Application UI', 'Forms'] return subcategories such as 'Input Groups'.
        """
        cache = self._current_cache()
        depth = len(parent_levels)
        return sorted(
            {
                levels[depth]
                for levels in (name.split(".") for name in cache.component_names)
                if len(levels) > depth and levels[:depth] == parent_levels
            }
        )

    def get_component_by_full_name(
        self,
        full_name: Annotated[
            str,
            "The full dotted path name of the component to retrieve (e.g., 'Application UI.Forms.Input Groups.Input with leading icon')",
        ],
        framework: Annotated[
            Framework,
            "REQUIRED: Target framework - 'html', 'react', or 'vue'",
        ],
        tailwind_version: Annotated[
            TailwindVersion,
            "REQUIRED: Tailwind CSS version - use '4' for new projects, '3' for legacy compatibility",
        ],
        mode: Annotated[
            Mode,
            "REQUIRED: Theme mode - use 'light', 'dark', or 'system' for Application UI/Marketing components; use 'none' for eCommerce components",
        ],
    ) -> Component:
        """Retrieve a specific TailwindPlus component by its full dotted path name.

        Validates that the mode parameter matches the component type:
        - Application UI and Marketing components require mode 'light', 'dark', or 'system'
        - eCommerce components require mode 'none'

        If the component is not found, raises ComponentNotFoundError with up to 5
        suggested component names based on partial matches.
        """
        cache = self._current_cache()
        snippet = self._get_validated_snippet(
            cache, full_name, framework, tailwind_version, mode
        )

        return Component.from_snippet(snippet, cache.version, full_name)

    def get_component_preview_by_full_name(
        self,
        full_name: Annotated[
            str,
            "The full dotted path name of the component to retrieve preview for (e.g., 'Application UI.Forms.Input Groups.Input with leading icon')",
        ],
        framework: Annotated[
            Framework,
            "REQUIRED: Target framework - 'html', 'react', or 'vue'",
        ],
        tailwind_version: Annotated[
            TailwindVersion,
            "REQUIRED: Tailwind CSS version - use '4' for new projects, '3' for legacy compatibility",
        ],
        mode: Annotated[
            Mode,
            "REQUIRED: Theme mode - use 'light', 'dark', or 'system' for Application UI/Marketing components; use 'none' for eCommerce components",
        ],
    ) -> str:
        """Retrieve the preview HTML for a specific TailwindPlus component.

        Validates that the mode parameter matches the component type:
        - Application UI and Marketing components require mode 'light', 'dark', or 'system'
        - eCommerce components require mode 'none'

        If the component is not found, raises ComponentNotFoundError with up to 5
        suggested component names based on partial matches.
        """
        cache = self._current_cache()
        snippet = self._get_validated_snippet(
            cache, full_name, framework, tailwind_version, mode
        )

        return snippet["preview"]


def _retry_while_in_use[Result](operation: Callable[[], Result]) -> Result:
    """Run a file operation, retrying it while it fails for a file in use.

    On Windows, a file another process has open cannot be replaced or
    removed, and may not be opened, and antivirus, the search indexer or
    another server checking the cache holds files open for a moment.
    """
    deadline = time.monotonic() + _FILE_IN_USE_RETRY_SECONDS
    while True:
        try:
            return operation()
        except PermissionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(_FILE_IN_USE_RETRY_INTERVAL_SECONDS)


def _remove_files(*paths: str) -> None:
    """Remove files, leaving those that are gone or, on Windows, open."""
    for path in paths:
        try:
            os.remove(path)
        except OSError:
            pass


def _sync_to_disk(file: BinaryIO) -> None:
    """Write a file's data through to the disk.

    On macOS, fsync leaves the data in the drive's cache, which may write it
    after later writes, such as a rename; F_FULLFSYNC flushes that cache too.
    Only some filesystems support F_FULLFSYNC, such as APFS but not network
    filesystems, and on the others the file is synced with fsync.
    """
    if hasattr(fcntl, "F_FULLFSYNC"):
        try:
            fcntl.fcntl(file.fileno(), fcntl.F_FULLFSYNC)
            return
        except OSError:
            pass
    os.fsync(file.fileno())


@contextmanager
def _build_lock(cache_path: str, wait: bool = True) -> Iterator[bool]:
    """Hold an exclusive lock on the cache's lock file, creating the cache
    directory if needed, so servers starting at once build the cache one at a
    time, yielding whether the lock was taken.

    Without waiting, the lock is not taken when another server holds it,
    which means that server is building the cache.
    """
    os.makedirs(os.path.dirname(cache_path), exist_ok=True)
    lock_path = f"{cache_path}.lock"
    if fcntl is not None:
        for attempts_left in reversed(range(_LOCK_ATTEMPTS)):
            with open(lock_path, "a") as lock_file:
                try:
                    fcntl.flock(
                        lock_file,
                        fcntl.LOCK_EX if wait else fcntl.LOCK_EX | fcntl.LOCK_NB,
                    )
                except BlockingIOError:
                    yield False
                    return
                # A server removing the cache may have removed the file since it
                # was opened; its lock then excludes no one.
                try:
                    removed = not os.path.samestat(
                        os.fstat(lock_file.fileno()), os.stat(lock_path)
                    )
                except FileNotFoundError:
                    removed = True
                if not removed or not attempts_left:
                    yield True
                    return

    with open(lock_path, "a") as lock_file:
        # On Windows, the lock is on the file's first byte. A waiting lock in
        # msvcrt gives up after about ten seconds, so it is retried here.
        lock_file.seek(0)
        while True:
            try:
                msvcrt.locking(lock_file.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except PermissionError:
                if not wait:
                    yield False
                    return
                time.sleep(_LOCK_RETRY_SECONDS)
        try:
            yield True
        finally:
            # Windows may release the lock of a closed file only later.
            lock_file.seek(0)
            msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)


def _components(tailwindplus_data: dict) -> Iterator[tuple[str, list[dict]]]:
    """Yield each component's full name and snippets from the data's tree."""

    def walk(node: dict, path: list[str]) -> Iterator[tuple[str, list[dict]]]:
        for key, value in node.items():
            if isinstance(value, dict) and "snippets" in value:
                yield ".".join([*path, key]), value["snippets"]
            elif isinstance(value, dict):
                yield from walk(value, [*path, key])

    return walk(tailwindplus_data, [])


def _variant(snippet: dict) -> tuple[str, str, str]:
    """Return a snippet's framework, Tailwind version and mode as stored."""
    return snippet["name"], str(snippet["version"]), snippet["mode"] or "none"


def _text_code(snippets: list[dict]) -> tuple[str, str]:
    """Return the HTML and React code a component's searchable text comes from.

    Prose and parts are the same across frameworks and modes, so they come from
    one snippet per framework; Tailwind 4 snippets are preferred.
    """

    def code(framework: str) -> str:
        by_version = {
            str(s["version"]): s["code"] for s in snippets if s["name"] == framework
        }
        return by_version.get("4", by_version.get("3", ""))

    return code("html"), code("react")


@contextmanager
def _worker_pool(snippet_count: int) -> Iterator[ProcessPoolExecutor | None]:
    """Yield worker processes for parsing code, or None when there are too few
    snippets to repay starting them.

    One CPU is left for the caller's work. Workers are spawned, not forked,
    because forking a process that may run threads can deadlock the child.
    Yields None, too, when the pool cannot be created.
    """
    if snippet_count < _PARALLEL_PARSING_MIN_SNIPPETS:
        yield None
        return
    try:
        pool = ProcessPoolExecutor(
            max_workers=min(_MAX_WORKERS, max(1, (os.process_cpu_count() or 2) - 1)),
            mp_context=multiprocessing.get_context("spawn"),
            initializer=_exit_with_parent,
        )
    except OSError as error:
        _warn_parsing_in_process(error)
        yield None
        return
    try:
        yield pool
    finally:
        pool.shutdown(cancel_futures=True)


def _build_in_process(data_file: str, cache_path: str, reports: Connection) -> None:
    """Build a cache, run in the process the server starts for it.

    It reports to the server twice: once the data file is read and checked,
    or found built by another server, and once the cache is built. Each
    report is None for success, or the exception.
    """
    _exit_with_parent()
    builder = TailwindPlus._builder(cache_path)
    data_read = False

    def report_data_read() -> None:
        nonlocal data_read
        _send_build_report(reports, None)
        data_read = True

    try:
        builder._build(data_file, report_data_read)
    except Exception as error:
        _send_build_report(reports, error)
        return
    if not data_read:
        # Another server built the cache from the same, valid, data file.
        _send_build_report(reports, None)
    _send_build_report(reports, None)


def _send_build_report(reports: Connection, error: Exception | None) -> None:
    """Send a build report: None for success, or an error as its text.

    Exceptions are not sent themselves: some carry their input, as a JSON
    parse error carries the whole data file.
    """
    reports.send(
        None if error is None else RuntimeError(f"{type(error).__name__}: {error}")
    )


def _receive_build_report(
    reports: Connection, process: BaseProcess
) -> Exception | None:
    """Return the build process's next report: None for success, or an
    exception with the error's text."""
    try:
        return reports.recv()
    except EOFError:
        process.join()
        return RuntimeError(
            f"The cache build process exited with status {process.exitcode}"
        )


def _exit_with_parent() -> None:
    """Start a thread that ends this process, spawned by multiprocessing, once
    its parent is gone.

    A server killed outright, as by SIGKILL, cannot stop its cache build or
    the build's workers, and they would otherwise run, or wait for work,
    indefinitely. The parent's sentinel becomes ready when the parent exits:
    on Windows it is a handle to the parent process, and on POSIX a pipe the
    parent holds open.
    """
    parent = multiprocessing.parent_process()

    def watch() -> None:
        multiprocessing.connection.wait([parent.sentinel])
        os._exit(1)

    threading.Thread(target=watch, daemon=True).start()


class _Mapped[Result]:
    """A function's results for each of a list of argument tuples, computed
    once per distinct tuple.

    With a worker pool, they are computed in the workers while the caller does
    other work; without one, or when its workers cannot start or fail, when
    they are asked for.
    """

    def __init__(
        self,
        function: Callable[..., Result],
        arguments: list[tuple],
        pool: ProcessPoolExecutor | None,
    ) -> None:
        self._function = function
        self._arguments = arguments
        self._unique_arguments = list(dict.fromkeys(arguments))
        self._pending = None
        if pool is not None and self._unique_arguments:
            # Submits every task now, starting the workers; the results are
            # collected in order.
            try:
                self._pending = pool.map(
                    function, *zip(*self._unique_arguments, strict=True), chunksize=64
                )
            except (OSError, BrokenProcessPool) as error:
                _warn_parsing_in_process(error)

    def results(self) -> list[Result]:
        """Return the result for each argument tuple, in order."""
        return list(self.iter_results())

    def iter_results(self) -> Iterator[Result]:
        """Yield the result for each argument tuple, in order, each as soon as
        it is computed."""
        unique_results = self._iter_unique_results()
        results_by_arguments: dict[tuple, Result] = {}
        for arguments in self._arguments:
            # Distinct tuples are computed in the order of their first
            # occurrences, so a tuple not yet seen is the next one computed.
            if arguments not in results_by_arguments:
                results_by_arguments[arguments] = next(unique_results)
            yield results_by_arguments[arguments]

    def _iter_unique_results(self) -> Iterator[Result]:
        """Yield the result for each distinct argument tuple, in order: from the
        workers, then, if they fail, from this process for those remaining."""
        computed = 0
        if self._pending is not None:
            try:
                for result in self._pending:
                    computed += 1
                    yield result
                return
            except BrokenProcessPool as error:
                _warn_parsing_in_process(error)
        for arguments in self._unique_arguments[computed:]:
            yield self._function(*arguments)


def _warn_parsing_in_process(error: BaseException) -> None:
    logger.warning(
        "Parsing component code in this process; worker processes could not "
        "start or failed: %s",
        error,
    )


def _split_text(text: str) -> list[str]:
    """Split search index text back into its fragments."""
    return text.split(_TEXT_SEPARATOR) if text else []


def _capped_prose(fragments: list[str]) -> list[str]:
    """Keep the leading fragments within MAX_RESULT_PROSE_CHARS, marking a cut
    with a final '…'."""
    kept, length = [], 0
    for fragment in fragments:
        length += len(fragment)
        if length > MAX_RESULT_PROSE_CHARS:
            return [*kept, "…"]
        kept.append(fragment)
    return kept


def _strip_match_marks(text: str) -> str:
    """Remove the marks that search queries put around matched terms."""
    return text.replace(_MATCH_START, "").replace(_MATCH_END, "")
