import errno
import json
import multiprocessing
import os
import pickle
import shutil
import sqlite3
import sys
import threading
import time
from array import array
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from multiprocessing.connection import Connection

import pytest

from mcp_tailwindplus import tailwind_plus
from mcp_tailwindplus.tailwind_plus import (
    MAX_RESULT_PROSE_CHARS,
    MAX_SEARCH_RESULTS,
    MAX_SEARCH_WORDS,
    MIN_COMPONENT_COVERAGE,
    CodeMatch,
    Component,
    ComponentNotFoundError,
    Framework,
    Language,
    Mode,
    TailwindPlus,
    TailwindVersion,
    _capped_prose,
)

try:
    import fcntl
except ImportError:
    fcntl = None


@pytest.fixture
def sample_data():
    """Fragment of real TailwindPlus component data for testing with new format."""
    return {
        "version": "test-2025-07-15",
        "downloaded_at": "2025-07-15T00:00:00.000Z",
        "component_count": 4,
        "download_duration": "1.0s",
        "downloader_version": "3.0.0",
        "descriptions": {
            "products": {
                "Application UI": {"description": "Form layouts, tables, modal dialogs"}
            },
            "subcategories": {
                "Application UI.Navigation.Breadcrumbs": {
                    "description": "Breadcrumb examples for Tailwind CSS.",
                    "introduction": "Show users where they are in a site hierarchy.",
                }
            },
        },
        "tailwindplus": {
            "Application UI": {
                "Forms": {
                    "Input Groups": {
                        "Label with leading icon": {
                            "name": "Label with leading icon",
                            "snippets": [
                                {
                                    "code": """<div>
  <label for="email" class="block text-sm font-medium leading-6 text-gray-900">Email</label>
  <div class="relative mt-2 rounded-md shadow-sm">
    <div class="pointer-events-none absolute inset-y-0 left-0 flex items-center pl-3">
      <svg class="h-5 w-5 text-gray-400" viewBox="0 0 20 20" fill="currentColor" aria-hidden="true">
        <path d="M3 4a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2v12a2 2 0 0 1-2-2V4z" />
      </svg>
    </div>
    <input type="email" name="email" id="email" class="block w-full rounded-md border-0 py-1.5 pl-10 text-gray-900 ring-1 ring-inset ring-gray-300 placeholder:text-gray-400 focus:ring-2 focus:ring-inset focus:ring-indigo-600 sm:text-sm sm:leading-6" placeholder="you@example.com">
  </div>
</div>""",
                                    "language": "html",
                                    "mode": "light",
                                    "name": "html",
                                    "preview": "<div>Email input preview</div>",
                                    "supportsDarkMode": False,
                                    "version": 4,
                                },
                                {
                                    "code": """import { EnvelopeIcon } from '@heroicons/react/20/solid'

<div>
  <label for="email" class="block text-sm font-medium leading-6 text-gray-900">Email</label>
  <div class="relative mt-2 rounded-md shadow-sm">
    <input type="email" name="email" id="email" class="block w-full rounded-md border-0 py-1.5 pl-10 text-gray-900 ring-1 ring-inset ring-gray-300 placeholder:text-gray-400 focus:ring-2 focus:ring-inset focus:ring-indigo-600 sm:text-sm sm:leading-6" placeholder="you@example.com">
  </div>
</div>""",
                                    "language": "jsx",
                                    "mode": "light",
                                    "name": "react",
                                    "preview": "<div>Email input React preview</div>",
                                    "supportsDarkMode": False,
                                    "version": 4,
                                },
                            ],
                        }
                    },
                    "Select Menus": {
                        "Simple": {
                            "name": "Simple",
                            "snippets": [
                                {
                                    "code": """<div>
  <label for="location" class="block text-sm font-medium leading-6 text-gray-900">Location</label>
  <select id="location" name="location" class="mt-2 block w-full rounded-md border-0 py-1.5 pl-3 pr-10 text-gray-900 ring-1 ring-inset ring-gray-300 focus:ring-2 focus:ring-indigo-600 sm:text-sm sm:leading-6">
    <option>United States</option>
    <option>Canada</option>
    <option>Mexico</option>
  </select>
</div>""",
                                    "language": "html",
                                    "mode": "light",
                                    "name": "html",
                                    "preview": "<div>Select menu preview</div>",
                                    "supportsDarkMode": True,
                                    "version": 4,
                                }
                            ],
                        }
                    },
                },
                "Navigation": {
                    "Breadcrumbs": {
                        "Simple": {
                            "name": "Simple",
                            "snippets": [
                                {
                                    "code": """<nav class="flex" aria-label="Breadcrumb">
  <ol role="list" class="flex items-center space-x-4">
    <li>
      <div>
        <a href="#" class="text-gray-400 hover:text-gray-500">
          <svg class="h-5 w-5 flex-shrink-0" viewBox="0 0 20 20" fill="currentColor" aria-hidden="true">
            <path fill-rule="evenodd" d="M9.293 2.293a1 1 0 011.414 0l7 7A1 1 0 0117 10v8a1 1 0 01-1 1h-2a1 1 0 01-1-1v-3a1 1 0 00-1-1H8a1 1 0 00-1 1v3a1 1 0 01-1 1H4a1 1 0 01-1-1v-8a1 1 0 01.293-.707l7-7z" clip-rule="evenodd" />
          </svg>
          <span class="sr-only">Home</span>
        </a>
      </div>
    </li>
    <li>
      <div class="flex items-center">
        <svg class="h-5 w-5 flex-shrink-0 text-gray-300" fill="currentColor" viewBox="0 0 20 20" aria-hidden="true">
          <path d="M5.555 17.776l8-16 .894.448-8 16-.894-.448z" />
        </svg>
        <a href="#" class="ml-4 text-sm font-medium text-gray-500 hover:text-gray-700">Projects</a>
      </div>
    </li>
  </ol>
</nav>""",
                                    "language": "html",
                                    "mode": None,
                                    "name": "html",
                                    "preview": "<nav>Breadcrumb preview</nav>",
                                    "supportsDarkMode": False,
                                    "version": 4,
                                }
                            ],
                        }
                    }
                },
            },
            "Ecommerce": {
                "Product Lists": {
                    "Simple": {
                        "name": "Simple",
                        "snippets": [
                            {
                                "code": """<div class="bg-white">
  <div class="mx-auto max-w-2xl px-4 py-16 sm:px-6 sm:py-24 lg:max-w-7xl lg:px-8">
    <h2 class="text-2xl font-bold tracking-tight text-gray-900">Customers also purchased</h2>
    <div class="mt-6 grid grid-cols-1 gap-x-6 gap-y-10 sm:grid-cols-2 lg:grid-cols-4 xl:gap-x-8">
      <div class="group relative">
        <div class="aspect-h-1 aspect-w-1 w-full overflow-hidden rounded-md bg-gray-200 lg:aspect-none group-hover:opacity-75 lg:h-80">
          <img src="#" alt="Product" class="h-full w-full object-cover object-center lg:h-full lg:w-full">
        </div>
        <div class="mt-4 flex justify-between">
          <div>
            <h3 class="text-sm text-gray-700">Basic Tee</h3>
            <p class="mt-1 text-sm text-gray-500">Black</p>
          </div>
          <p class="text-sm font-medium text-gray-900">$35</p>
        </div>
      </div>
    </div>
  </div>
</div>""",
                                "language": "html",
                                "mode": None,
                                "name": "html",
                                "preview": "<div>Product list preview</div>",
                                "supportsDarkMode": False,
                                "version": 4,
                            }
                        ],
                    }
                }
            },
        },
    }


@pytest.fixture
def data_file(sample_data, tmp_path):
    """Write sample data to a temp file and return its path."""
    path = tmp_path / "test-data.json"
    path.write_text(json.dumps(sample_data))
    return str(path)


@pytest.fixture
def tailwind_plus_instance(data_file, tmp_path):
    """Create a TailwindPlus instance from the temp data file."""
    with TailwindPlus(data_file, cache_dir=str(tmp_path)) as instance:
        yield instance


class TestTailwindPlus:
    def test_init_loads_data(self, tailwind_plus_instance, sample_data):
        """Test that initialization loads data correctly."""
        assert tailwind_plus_instance.version == "test-2025-07-15"
        assert len(tailwind_plus_instance.list_component_names()) > 0

    def test_get_component_paths(self, tailwind_plus_instance):
        """Test that component paths are extracted correctly."""
        expected_paths = [
            "Application UI.Forms.Input Groups.Label with leading icon",
            "Application UI.Forms.Select Menus.Simple",
            "Application UI.Navigation.Breadcrumbs.Simple",
            "Ecommerce.Product Lists.Simple",
        ]

        paths = tailwind_plus_instance.list_component_names()
        assert sorted(paths) == sorted(expected_paths)

    def test_list_component_names(self, tailwind_plus_instance):
        """Test listing all component names."""
        names = tailwind_plus_instance.list_component_names()

        assert isinstance(names, list)
        assert len(names) == 4
        assert "Application UI.Forms.Input Groups.Label with leading icon" in names
        assert "Application UI.Forms.Select Menus.Simple" in names
        assert "Application UI.Navigation.Breadcrumbs.Simple" in names
        assert "Ecommerce.Product Lists.Simple" in names

    @pytest.mark.parametrize(
        ("prefix", "expected"),
        [
            (
                "Application UI.Forms",
                [
                    "Application UI.Forms.Input Groups.Label with leading icon",
                    "Application UI.Forms.Select Menus.Simple",
                ],
            ),
            (
                "application ui.forms.",
                [
                    "Application UI.Forms.Input Groups.Label with leading icon",
                    "Application UI.Forms.Select Menus.Simple",
                ],
            ),
            ("Ecommerce", ["Ecommerce.Product Lists.Simple"]),
            ("Ecommerce.Product Lists.Simple", ["Ecommerce.Product Lists.Simple"]),
            ("Application UI.Form", []),
            ("Marketing", []),
        ],
    )
    def test_list_component_names_by_prefix(
        self, tailwind_plus_instance, prefix, expected
    ):
        """The prefix matches whole levels of the dotted name, ignoring case."""
        assert tailwind_plus_instance.list_component_names(prefix) == expected

    def test_get_component_by_full_name_exists(self, tailwind_plus_instance):
        """Test getting an existing component by full name."""
        result = tailwind_plus_instance.get_component_by_full_name(
            "Application UI.Forms.Input Groups.Label with leading icon",
            Framework.HTML,
            TailwindVersion.V4,
            Mode.LIGHT,
        )

        assert isinstance(result, Component)
        assert (
            result.full_name
            == "Application UI.Forms.Input Groups.Label with leading icon"
        )
        assert result.name == "Label with leading icon"
        assert result.version == "test-2025-07-15"
        assert result.framework == Framework.HTML
        assert result.language == Language.HTML
        assert result.tailwind_version == TailwindVersion.V4
        assert result.mode == Mode.LIGHT
        assert not result.supportsDarkMode
        assert isinstance(result.code, str)
        assert "Email" in result.code

    def test_get_component_by_full_name_not_exists(self, tailwind_plus_instance):
        """Test getting a non-existent component by name."""
        with pytest.raises(ComponentNotFoundError) as exc_info:
            tailwind_plus_instance.get_component_by_full_name(
                "nonexistent.component", Framework.HTML, TailwindVersion.V4, Mode.LIGHT
            )

        assert exc_info.value.component_name == "nonexistent.component"

    def test_search_component_names(self, tailwind_plus_instance):
        """Words in the dotted name match."""
        results = tailwind_plus_instance.search_component_names("Forms")

        assert sorted(result.full_name for result in results) == [
            "Application UI.Forms.Input Groups.Label with leading icon",
            "Application UI.Forms.Select Menus.Simple",
        ]

    def test_search_components_case_insensitive(self, tailwind_plus_instance):
        """Test that search is case insensitive."""
        results_lower = tailwind_plus_instance.search_component_names("breadcrumbs")
        results_upper = tailwind_plus_instance.search_component_names("BREADCRUMBS")

        assert results_lower == results_upper
        assert [result.full_name for result in results_lower] == [
            "Application UI.Navigation.Breadcrumbs.Simple"
        ]

    def test_search_components_no_match(self, tailwind_plus_instance):
        """Test searching with no matches."""
        assert tailwind_plus_instance.search_component_names("nonexistent") == []

    def test_explicit_data_file_path(self, sample_data, tmp_path):
        """Test that TailwindPlus loads data from explicitly provided file path."""
        test_file = tmp_path / "tailwindplus-components-test.json"

        with open(test_file, "w") as f:
            json.dump(sample_data, f)

        with TailwindPlus(str(test_file), cache_dir=str(tmp_path)) as instance:
            component_names = instance.list_component_names()
        expected_names = [
            "Application UI.Forms.Input Groups.Label with leading icon",
            "Application UI.Forms.Select Menus.Simple",
            "Application UI.Navigation.Breadcrumbs.Simple",
            "Ecommerce.Product Lists.Simple",
        ]
        assert all(name in component_names for name in expected_names)

    def test_list_tailwindplus_information(self, tailwind_plus_instance):
        """Test that list_tailwindplus_information returns metadata correctly."""
        info = tailwind_plus_instance.list_tailwindplus_information()

        assert isinstance(info, dict)
        assert info["version"] == "test-2025-07-15"
        assert info["downloaded_at"] == "2025-07-15T00:00:00.000Z"
        assert info["component_count"] == 4
        assert info["download_duration"] == "1.0s"
        assert info["downloader_version"] == "3.0.0"


class TestComponentSearch:
    """Test search across names, prose, parts and descriptions."""

    EMAIL_INPUT = "Application UI.Forms.Input Groups.Label with leading icon"
    BREADCRUMBS = "Application UI.Navigation.Breadcrumbs.Simple"

    def _names(self, results):
        return [result.full_name for result in results]

    def test_prose_match_returns_prose_and_parts(self, tailwind_plus_instance):
        [result] = tailwind_plus_instance.search_component_names("you@example")

        assert result.full_name == self.EMAIL_INPUT
        assert result.prose == ["Email", "you@example.com"]
        assert result.parts == ["envelope icon"]
        assert result.description is None

    def test_part_match(self, tailwind_plus_instance):
        results = tailwind_plus_instance.search_component_names("envelope")
        assert self._names(results) == [self.EMAIL_INPUT]

    def test_matched_description_is_returned(self, tailwind_plus_instance):
        [result] = tailwind_plus_instance.search_component_names("hierarchy")

        assert result.full_name == self.BREADCRUMBS
        assert result.description == (
            "Breadcrumb examples for Tailwind CSS. "
            "Show users where they are in a site hierarchy."
        )

    def test_description_comes_with_first_result_of_subcategory(
        self, sample_data, tmp_path
    ):
        """Components of a subcategory share its description, so it is returned
        once."""
        breadcrumbs = sample_data["tailwindplus"]["Application UI"]["Navigation"][
            "Breadcrumbs"
        ]
        breadcrumbs["With chevrons"] = {
            **breadcrumbs["Simple"],
            "name": "With chevrons",
        }
        path = tmp_path / "two-breadcrumbs.json"
        path.write_text(json.dumps(sample_data))

        with TailwindPlus(str(path), cache_dir=str(tmp_path)) as tailwind_plus:
            results = tailwind_plus.search_component_names("hierarchy")

        assert len(results) == 2
        assert results[0].description is not None
        assert results[1].description is None

    def test_unmatched_description_is_omitted(self, tailwind_plus_instance):
        [result] = tailwind_plus_instance.search_component_names("projects")

        assert result.full_name == self.BREADCRUMBS
        assert result.description is None

    def test_product_descriptions_are_not_searched(self, tailwind_plus_instance):
        assert tailwind_plus_instance.search_component_names("tables") == []

    def test_partial_and_stemmed_words(self, tailwind_plus_instance):
        assert self._names(
            tailwind_plus_instance.search_component_names("breadcr")
        ) == [self.BREADCRUMBS]
        assert self._names(tailwind_plus_instance.search_component_names("emails")) == [
            self.EMAIL_INPUT
        ]

    def test_all_words_before_any_word(self, tailwind_plus_instance):
        """Components matching every word win; without any, those matching some
        word are returned."""
        assert self._names(
            tailwind_plus_instance.search_component_names("email label")
        ) == [self.EMAIL_INPUT]
        assert sorted(
            self._names(tailwind_plus_instance.search_component_names("email projects"))
        ) == [self.EMAIL_INPUT, self.BREADCRUMBS]

    def test_limit(self, tailwind_plus_instance):
        assert (
            len(tailwind_plus_instance.search_component_names("simple", limit=1)) == 1
        )

    @pytest.mark.parametrize("limit", [0, MAX_SEARCH_RESULTS + 1])
    def test_limit_out_of_range(self, tailwind_plus_instance, limit):
        with pytest.raises(ValueError, match="limit must be between"):
            tailwind_plus_instance.search_component_names("simple", limit=limit)

    @pytest.mark.parametrize("search_term", ["", "  ", '"', 'email" OR *'])
    def test_query_syntax_is_searched_as_text(
        self, tailwind_plus_instance, search_term
    ):
        """Search terms are words, never FTS5 query syntax."""
        tailwind_plus_instance.search_component_names(search_term)

    def test_repeated_and_excess_words(self, tailwind_plus_instance):
        """Repeated words are searched once, and words past MAX_SEARCH_WORDS
        are ignored, so a long search term stays fast."""
        begun = time.perf_counter()
        results = tailwind_plus_instance.search_component_names("email " * 10_000)
        assert time.perf_counter() - begun < 0.5
        assert self._names(results) == [self.EMAIL_INPUT]

        unmatched = [f"zz{number}" for number in range(MAX_SEARCH_WORDS)]
        assert self._names(
            tailwind_plus_instance.search_component_names(
                " ".join(["email", *unmatched])
            )
        ) == [self.EMAIL_INPUT]
        assert (
            tailwind_plus_instance.search_component_names(
                " ".join([*unmatched, "email"])
            )
            == []
        )

    def test_long_prose_is_capped(self):
        fragment = "x" * (MAX_RESULT_PROSE_CHARS // 2)
        assert _capped_prose([fragment, fragment, fragment]) == [
            fragment,
            fragment,
            "…",
        ]

    def test_data_without_descriptions(self, sample_data, tmp_path):
        """Data files from downloaders before 4.0.0 have no descriptions."""
        del sample_data["descriptions"]
        path = tmp_path / "no-descriptions.json"
        path.write_text(json.dumps(sample_data))

        with TailwindPlus(str(path), cache_dir=str(tmp_path)) as tailwind_plus:
            results = tailwind_plus.search_component_names("projects")

        assert [result.description for result in results] == [None]


class TestCodeSearch:
    """Test finding the components code was copied from."""

    EMAIL_INPUT = "Application UI.Forms.Input Groups.Label with leading icon"
    SELECT_MENU = "Application UI.Forms.Select Menus.Simple"

    def _code(self, tailwind_plus_instance, full_name, framework=Framework.HTML):
        return tailwind_plus_instance.get_component_by_full_name(
            full_name, framework, TailwindVersion.V4, Mode.LIGHT
        ).code

    def test_component_code_matches_itself(self, tailwind_plus_instance):
        code = self._code(tailwind_plus_instance, self.SELECT_MENU)

        [first, *_] = tailwind_plus_instance.search_components_by_code(
            code, Framework.HTML
        )

        assert first == CodeMatch(
            full_name=self.SELECT_MENU,
            tailwind_version=TailwindVersion.V4,
            mode=Mode.LIGHT,
            similarity=1.0,
        )

    def test_edited_part_matches(self, tailwind_plus_instance):
        """The input of the email field, with its classes reordered and wrapped
        in a new element, still matches the email field first."""
        code = """<form class="space-y-4">
  <input type="email" class="sm:leading-6 sm:text-sm focus:ring-indigo-600 focus:ring-inset focus:ring-2 placeholder:text-gray-400 ring-gray-300 ring-inset ring-1 text-gray-900 pl-10 py-1.5 border-0 rounded-md w-full block">
</form>"""

        matches = tailwind_plus_instance.search_components_by_code(code, Framework.HTML)

        assert matches[0].full_name == self.EMAIL_INPUT
        assert matches[0].similarity < 1

    def test_framework_variants_only(self, tailwind_plus_instance):
        """React code is compared only with React variants."""
        code = self._code(tailwind_plus_instance, self.EMAIL_INPUT, Framework.REACT)

        matches = tailwind_plus_instance.search_components_by_code(
            code, Framework.REACT
        )

        assert [match.full_name for match in matches] == [self.EMAIL_INPUT]

    @pytest.mark.parametrize(
        "code", ["", "plain text", '<div class="unknown-class"></div>']
    )
    def test_code_sharing_nothing(self, tailwind_plus_instance, code):
        assert (
            tailwind_plus_instance.search_components_by_code(code, Framework.HTML) == []
        )

    def test_limit(self, tailwind_plus_instance):
        code = '<div class="block text-sm font-medium leading-6 text-gray-900"></div>'
        matches = tailwind_plus_instance.search_components_by_code(
            code, Framework.HTML, limit=1
        )
        assert len(matches) == 1

    @pytest.mark.parametrize("limit", [0, MAX_SEARCH_RESULTS + 1])
    def test_limit_out_of_range(self, tailwind_plus_instance, limit):
        with pytest.raises(ValueError, match="limit must be between"):
            tailwind_plus_instance.search_components_by_code(
                "<div></div>", Framework.HTML, limit=limit
            )


class TestFindComponentsInCode:
    """Test finding the several components a file was assembled from."""

    EMAIL_INPUT = TestCodeSearch.EMAIL_INPUT
    SELECT_MENU = TestCodeSearch.SELECT_MENU

    def _code(self, tailwind_plus, full_name):
        return tailwind_plus.get_component_by_full_name(
            full_name, Framework.HTML, TailwindVersion.V4, Mode.LIGHT
        ).code

    def test_each_component_of_a_file_is_found_once(self, tailwind_plus_instance):
        email = self._code(tailwind_plus_instance, self.EMAIL_INPUT)
        select = self._code(tailwind_plus_instance, self.SELECT_MENU)

        found = tailwind_plus_instance.find_components_in_code(
            f"<main>{email}{select}{email}</main>", Framework.HTML
        )

        assert sorted(component.full_name for component in found) == [
            self.EMAIL_INPUT,
            self.SELECT_MENU,
        ]
        assert found[0].coverage == 1.0
        assert found[0].tailwind_version is TailwindVersion.V4
        assert found[0].mode is Mode.LIGHT

    def test_edited_component_is_found(self, tailwind_plus_instance):
        code = self._code(tailwind_plus_instance, self.EMAIL_INPUT).replace(
            "gray", "slate"
        )

        [first, *_] = tailwind_plus_instance.find_components_in_code(
            code, Framework.HTML
        )

        assert first.full_name == self.EMAIL_INPUT
        assert MIN_COMPONENT_COVERAGE <= first.coverage < 1

    def test_component_with_little_in_the_code_is_not_found(
        self, tailwind_plus_instance
    ):
        """Sharing a common class or two is not containing a component."""
        code = '<p class="block text-gray-900">Hello</p>'

        assert tailwind_plus_instance.search_components_by_code(code, Framework.HTML)
        assert (
            tailwind_plus_instance.find_components_in_code(code, Framework.HTML) == []
        )

    @pytest.mark.parametrize(
        "code", ["", "plain text", '<div class="unknown-class"></div>']
    )
    def test_code_sharing_nothing(self, tailwind_plus_instance, code):
        assert (
            tailwind_plus_instance.find_components_in_code(code, Framework.HTML) == []
        )


class TestSQLiteCache:
    """Test SQLite cache creation, reuse, and rebuild."""

    def test_parallel_build_matches_serial_build(
        self, data_file, tmp_path, monkeypatch
    ):
        """Code parsed in worker processes indexes the same as code parsed in
        the building process.

        Token ids follow the iteration order of token sets, which varies between
        processes, so tokens are compared by what they are.
        """
        queries = {
            "search": "SELECT * FROM component_search",
            "snippets": """
                SELECT full_name, framework, tailwind_version, mode,
                    ROUND(weight, 9)
                FROM structure_snippets
            """,
            "tokens": """
                SELECT framework, token, weight FROM structure_tokens
            """,
        }

        def token_snippets(db):
            """Each token with the snippets having it, by their variants."""
            variants = {
                row["id"]: (row["full_name"], row["tailwind_version"], row["mode"])
                for row in db.execute("SELECT * FROM structure_snippets")
            }
            for row in db.execute("SELECT * FROM structure_tokens"):
                snippet_ids = array(tailwind_plus._SNIPPET_ID_TYPECODE)
                snippet_ids.frombytes(row["snippet_ids"])
                for snippet_id in snippet_ids:
                    yield row["framework"], row["token"], *variants[snippet_id]

        def contents(cache_dir):
            with TailwindPlus(data_file, cache_dir=str(cache_dir)) as tailwind_plus:
                with tailwind_plus._reading() as db:
                    return {
                        "token snippets": sorted(token_snippets(db)),
                        **{
                            name: sorted(map(tuple, db.execute(query)))
                            for name, query in queries.items()
                        },
                    }

        serial = contents(tmp_path / "serial")
        monkeypatch.setattr(tailwind_plus, "_PARALLEL_PARSING_MIN_SNIPPETS", 1)
        parallel = contents(tmp_path / "parallel")

        assert parallel == serial

    def test_data_file_replaced_during_build_is_rebuilt_next(
        self, data_file, tmp_path, monkeypatch
    ):
        """A data file replaced after it is read leaves a cache recording the
        file as read, so the next start rebuilds it."""
        read_data_file = TailwindPlus._read_data_file

        def read_then_replace(path):
            read = read_data_file(path)
            with open(path, "a") as file:
                file.write(" ")
            return read

        monkeypatch.setattr(
            TailwindPlus, "_read_data_file", staticmethod(read_then_replace)
        )
        cache_dir = str(tmp_path / "cache")
        TailwindPlus(data_file, cache_dir=cache_dir).close()

        cache_path = TailwindPlus._get_cache_path(data_file, cache_dir)
        assert TailwindPlus._cache_is_stale(cache_path, data_file)

    def test_build_removes_files_of_killed_builds(self, data_file, tmp_path):
        """A build killed before it could clean up leaves its partial file;
        the next build removes it."""
        cache_dir = tmp_path / "cache"
        cache_dir.mkdir()
        cache_path = TailwindPlus._get_cache_path(data_file, str(cache_dir))
        killed_build = cache_dir / f"{os.path.basename(cache_path)}.x1y2z3.building"
        killed_build.write_bytes(b"partial")

        TailwindPlus(data_file, cache_dir=str(cache_dir)).close()

        assert not killed_build.exists()
        assert os.path.exists(cache_path)

    def test_build_removes_stale_caches(self, sample_data, tmp_path):
        """A build removes the caches of data files that are gone or have
        changed, with their partial build files, and keeps those of unchanged
        data files. A gone data file's lock file is removed too, while a
        changed one's is kept for the cache's rebuild."""
        cache_dir = str(tmp_path / "cache")
        data_files = {}
        for name in ("gone", "changed", "unchanged", "current"):
            data_files[name] = tmp_path / f"{name}.json"
            data_files[name].write_text(json.dumps(sample_data))
        for name in ("gone", "changed", "unchanged"):
            TailwindPlus(str(data_files[name]), cache_dir=cache_dir).close()

        def cache_path(name):
            return TailwindPlus._get_cache_path(str(data_files[name]), cache_dir)

        killed_build = f"{cache_path('gone')}.x1y2z3.building"
        open(killed_build, "w").close()
        data_files["gone"].unlink()
        data_files["changed"].write_text(json.dumps(sample_data) + " ")

        TailwindPlus(str(data_files["current"]), cache_dir=cache_dir).close()

        assert not os.path.exists(cache_path("gone"))
        assert not os.path.exists(killed_build)
        assert not os.path.exists(f"{cache_path('gone')}.lock")
        assert not os.path.exists(cache_path("changed"))
        assert os.path.exists(f"{cache_path('changed')}.lock")
        assert os.path.exists(cache_path("unchanged"))
        assert os.path.exists(cache_path("current"))

    def test_spellings_of_a_data_file_path_share_a_cache(self, data_file, tmp_path):
        """Another spelling of the data file's path, through a symbolic link
        or, on Windows, in other letter case, names the same cache."""
        if sys.platform == "win32":
            other_spelling = data_file.upper()
        else:
            link = tmp_path / "link.json"
            link.symlink_to(data_file)
            other_spelling = str(link)
        cache_dir = str(tmp_path / "cache")

        assert TailwindPlus._get_cache_path(
            other_spelling, cache_dir
        ) == TailwindPlus._get_cache_path(data_file, cache_dir)

    @pytest.mark.skipif(
        sys.platform == "win32", reason="Symbolic links need privileges on Windows"
    )
    def test_cache_of_a_linked_data_file_is_kept_when_the_link_changes(
        self, sample_data, tmp_path
    ):
        """A link to a data file pointed at a new data file builds that file's
        cache, and the cache of the data file it pointed at before, which is
        unchanged and may serve other servers, is kept."""
        cache_dir = str(tmp_path / "cache")
        old, new = tmp_path / "old.json", tmp_path / "new.json"
        old.write_text(json.dumps(sample_data))
        new.write_text(json.dumps(sample_data) + " ")
        link = tmp_path / "current.json"
        link.symlink_to(old)
        TailwindPlus(str(link), cache_dir=cache_dir).close()
        old_cache = TailwindPlus._get_cache_path(str(old), cache_dir)

        link.unlink()
        link.symlink_to(new)
        TailwindPlus(str(link), cache_dir=cache_dir).close()

        assert os.path.exists(old_cache)
        assert os.path.exists(f"{old_cache}.lock")

    def test_build_removes_caches_named_for_another_spelling(
        self, sample_data, tmp_path
    ):
        """A cache named for another spelling of its data file's path, as an
        older version named caches, is removed with its lock file, and the
        cache named for the data file is kept."""
        cache_dir = tmp_path / "cache"
        data_files = {}
        for name in ("data", "current"):
            data_files[name] = tmp_path / f"{name}.json"
            data_files[name].write_text(json.dumps(sample_data))
        TailwindPlus(str(data_files["data"]), cache_dir=str(cache_dir)).close()
        cache_path = TailwindPlus._get_cache_path(
            str(data_files["data"]), str(cache_dir)
        )
        misnamed = cache_dir / "tailwindplus_components_cache_0123456789abcdef.db"
        shutil.copyfile(cache_path, misnamed)
        open(f"{misnamed}.lock", "w").close()

        TailwindPlus(str(data_files["current"]), cache_dir=str(cache_dir)).close()

        assert not misnamed.exists()
        assert not os.path.exists(f"{misnamed}.lock")
        assert os.path.exists(cache_path)

    def test_stale_cache_that_cannot_be_removed_is_not_reported_removed(
        self, sample_data, tmp_path, monkeypatch, caplog
    ):
        """A stale cache that cannot be removed, as on Windows while another
        server has it open, is logged as kept, not as removed."""
        cache_dir = str(tmp_path / "cache")
        changed = tmp_path / "changed.json"
        changed.write_text(json.dumps(sample_data))
        TailwindPlus(str(changed), cache_dir=cache_dir).close()
        changed.write_text(json.dumps(sample_data) + " ")
        changed_cache = TailwindPlus._get_cache_path(str(changed), cache_dir)
        current = tmp_path / "current.json"
        current.write_text(json.dumps(sample_data))
        remove = os.remove

        def refuse_changed_cache(path):
            if path == changed_cache:
                raise PermissionError(13, "The file is in use", path)
            remove(path)

        monkeypatch.setattr(os, "remove", refuse_changed_cache)
        with caplog.at_level("INFO"):
            TailwindPlus(str(current), cache_dir=cache_dir).close()

        assert os.path.exists(changed_cache)
        assert f"Stale cache {changed_cache} could not be removed" in caplog.text
        assert f"Removed stale cache {changed_cache}" not in caplog.text

    def test_cache_being_built_is_not_removed(self, sample_data, tmp_path):
        """A stale cache whose lock another server holds, while rebuilding it,
        is kept."""
        cache_dir = str(tmp_path / "cache")
        changed = tmp_path / "changed.json"
        changed.write_text(json.dumps(sample_data))
        TailwindPlus(str(changed), cache_dir=cache_dir).close()
        changed.write_text(json.dumps(sample_data) + " ")
        changed_cache = TailwindPlus._get_cache_path(str(changed), cache_dir)
        current = tmp_path / "current.json"
        current.write_text(json.dumps(sample_data))

        with tailwind_plus._build_lock(changed_cache):
            TailwindPlus(str(current), cache_dir=cache_dir).close()

        assert os.path.exists(changed_cache)

    def test_servers_starting_at_once_build_once(
        self, data_file, tmp_path, monkeypatch
    ):
        """Instances created at once with a stale cache read the data file and
        build the cache once; the others wait for it and open it."""
        build_cache = TailwindPlus._build_cache
        builds = []
        both_started = threading.Barrier(2)
        read_data_file = TailwindPlus._read_data_file
        reads = []

        def counted_read_data_file(path):
            reads.append(path)
            return read_data_file(path)

        monkeypatch.setattr(
            TailwindPlus, "_read_data_file", staticmethod(counted_read_data_file)
        )

        def slow_build_cache(self, *args):
            builds.append(threading.get_ident())
            # Give the other instance time to find the cache stale and wait.
            time.sleep(0.3)
            build_cache(self, *args)

        def start():
            both_started.wait()
            with TailwindPlus(data_file, cache_dir=str(tmp_path / "cache")) as tp:
                return tp.list_component_names()

        monkeypatch.setattr(TailwindPlus, "_build_cache", slow_build_cache)
        with ThreadPoolExecutor(max_workers=2) as pool:
            names = list(pool.map(lambda _: start(), range(2)))

        assert len(builds) == 1
        assert len(reads) == 1
        assert names[0] == names[1] != []

    @pytest.mark.parametrize("failure", ["cannot start", "breaks", "breaks partway"])
    def test_build_without_workers(
        self, data_file, tmp_path, monkeypatch, caplog, failure
    ):
        """When worker processes cannot start, or fail while parsing, code is
        parsed in the building process instead, from where the workers
        stopped."""
        with TailwindPlus(data_file, cache_dir=str(tmp_path / "serial")) as serial:
            expected = serial.search_components_by_code(
                serial.get_component_by_full_name(
                    TestCodeSearch.EMAIL_INPUT,
                    Framework.HTML,
                    TailwindVersion.V4,
                    Mode.LIGHT,
                ).code,
                Framework.HTML,
            )

        class FailingPool:
            def __init__(self, *args, **kwargs):
                pass

            def map(self, function, *iterables, chunksize=1):
                if failure == "cannot start":
                    raise BlockingIOError(35, "Resource temporarily unavailable")

                def broken():
                    if failure == "breaks partway":
                        yield function(*next(zip(*iterables, strict=True)))
                    raise BrokenProcessPool("a worker died")

                return broken()

            def shutdown(self, **kwargs):
                pass

        monkeypatch.setattr(tailwind_plus, "ProcessPoolExecutor", FailingPool)
        monkeypatch.setattr(tailwind_plus, "_PARALLEL_PARSING_MIN_SNIPPETS", 1)
        with TailwindPlus(data_file, cache_dir=str(tmp_path / "cache")) as tp:
            code = tp.get_component_by_full_name(
                TestCodeSearch.EMAIL_INPUT,
                Framework.HTML,
                TailwindVersion.V4,
                Mode.LIGHT,
            ).code
            assert tp.search_components_by_code(code, Framework.HTML) == expected
            assert tp.search_component_names("you@example")

        assert "Parsing component code in this process" in caplog.text

    def test_workers_are_limited_on_many_cpus(self, monkeypatch):
        """A machine with more CPUs than a Windows process pool takes workers
        for gets a pool of the most workers it takes."""
        sizes = []

        class RecordedPool(ProcessPoolExecutor):
            def __init__(self, max_workers, **kwargs):
                sizes.append(max_workers)
                super().__init__(max_workers, **kwargs)

        monkeypatch.setattr(tailwind_plus, "ProcessPoolExecutor", RecordedPool)
        monkeypatch.setattr(os, "process_cpu_count", lambda: 128)
        with tailwind_plus._worker_pool(tailwind_plus._PARALLEL_PARSING_MIN_SNIPPETS):
            pass

        assert sizes == [61]

    def test_interrupted_build_leaves_no_cache(self, data_file, tmp_path, monkeypatch):
        """A build that fails leaves neither a cache nor its partial file, only
        the lock file that every build uses."""

        def fail(*args):
            raise RuntimeError("build interrupted")

        monkeypatch.setattr(TailwindPlus, "_index_structure", fail)
        with pytest.raises(RuntimeError, match="build interrupted"):
            TailwindPlus(data_file, cache_dir=str(tmp_path / "cache"))

        assert [path.suffix for path in (tmp_path / "cache").iterdir()] == [".lock"]

    def test_cache_that_cannot_be_replaced_names_the_cause(
        self, data_file, tmp_path, monkeypatch
    ):
        """A build whose cache cannot be replaced, as on Windows while another
        server has it open, fails naming the cause and leaves no partial
        file."""

        def refuse(source, destination):
            raise PermissionError(13, "Access is denied", destination)

        monkeypatch.setattr(os, "replace", refuse)
        monkeypatch.setattr(tailwind_plus, "_FILE_IN_USE_RETRY_SECONDS", 0)
        with pytest.raises(RuntimeError, match="another running server") as error:
            TailwindPlus(data_file, cache_dir=str(tmp_path / "cache"))

        assert isinstance(error.value.__cause__, PermissionError)
        assert [path.suffix for path in (tmp_path / "cache").iterdir()] == [".lock"]

    def test_cache_in_use_for_a_moment_is_replaced(
        self, data_file, tmp_path, monkeypatch
    ):
        """A cache another program holds open for a moment, as antivirus does
        on Windows, is replaced once it is released."""
        replace = os.replace
        refusals = []

        def refuse_twice(source, destination):
            if len(refusals) < 2:
                refusals.append(destination)
                raise PermissionError(13, "Access is denied", destination)
            replace(source, destination)

        monkeypatch.setattr(os, "replace", refuse_twice)
        with TailwindPlus(data_file, cache_dir=str(tmp_path / "cache")) as tp:
            assert tp.list_component_names()

        assert len(refusals) == 2

    def test_failed_build_keeps_its_error_when_its_file_is_in_use(
        self, data_file, tmp_path, monkeypatch
    ):
        """A failed build whose file cannot be removed raises the build's
        error, not the removal's."""
        remove = os.remove

        def refuse_build_files(path):
            if path.endswith(".building"):
                raise PermissionError(13, "The file is in use", path)
            remove(path)

        def fail(*args):
            raise RuntimeError("build interrupted")

        monkeypatch.setattr(os, "remove", refuse_build_files)
        monkeypatch.setattr(TailwindPlus, "_index_structure", fail)
        with pytest.raises(RuntimeError, match="build interrupted"):
            TailwindPlus(data_file, cache_dir=str(tmp_path / "cache"))

    def test_build_syncs_through_a_writable_handle(
        self, data_file, tmp_path, monkeypatch
    ):
        """The build syncs its file to disk before it replaces the cache.
        Windows syncs a file only through a handle open for writing. POSIX
        syncs through any handle, so there the Windows rule is applied."""
        sync_to_disk = tailwind_plus._sync_to_disk
        synced = []

        def recorded_sync_to_disk(file):
            fd = file.fileno()
            if fcntl is not None:
                if fcntl.fcntl(fd, fcntl.F_GETFL) & os.O_ACCMODE == os.O_RDONLY:
                    raise OSError(errno.EBADF, os.strerror(errno.EBADF))
            sync_to_disk(file)
            synced.append(fd)

        monkeypatch.setattr(tailwind_plus, "_sync_to_disk", recorded_sync_to_disk)

        TailwindPlus(data_file, cache_dir=str(tmp_path / "cache")).close()

        assert synced

    @pytest.mark.skipif(sys.platform != "darwin", reason="macOS only")
    def test_build_flushes_the_drive_cache_on_macos(
        self, data_file, tmp_path, monkeypatch
    ):
        """On macOS, the build flushes its file through the drive's cache,
        which fsync leaves the data in."""
        real_fcntl = fcntl.fcntl
        commands = []

        def recorded_fcntl(fd, command, *args):
            commands.append(command)
            return real_fcntl(fd, command, *args)

        monkeypatch.setattr(fcntl, "fcntl", recorded_fcntl)

        TailwindPlus(data_file, cache_dir=str(tmp_path / "cache")).close()

        assert fcntl.F_FULLFSYNC in commands

    @pytest.mark.skipif(sys.platform != "darwin", reason="macOS only")
    def test_build_syncs_where_the_drive_cache_cannot_be_flushed(
        self, data_file, tmp_path, monkeypatch
    ):
        """On a macOS filesystem without F_FULLFSYNC, such as a network one,
        the build syncs its file with fsync instead."""
        real_fcntl = fcntl.fcntl
        fsync = os.fsync
        synced = []

        def unsupported_full_fsync(fd, command, *args):
            if command == fcntl.F_FULLFSYNC:
                raise OSError(errno.ENOTSUP, os.strerror(errno.ENOTSUP))
            return real_fcntl(fd, command, *args)

        def recorded_fsync(fd):
            fsync(fd)
            synced.append(fd)

        monkeypatch.setattr(fcntl, "fcntl", unsupported_full_fsync)
        monkeypatch.setattr(os, "fsync", recorded_fsync)

        TailwindPlus(data_file, cache_dir=str(tmp_path / "cache")).close()

        assert synced

    def test_cache_file_is_created(self, data_file, tmp_path):
        """Test that a cache DB file is created on first instantiation."""
        cache_dir = str(tmp_path / "cache")
        cache_path = TailwindPlus._get_cache_path(data_file, cache_dir)
        import os

        assert not os.path.exists(cache_path)

        TailwindPlus(data_file, cache_dir=cache_dir).close()

        assert os.path.exists(cache_path)

    def test_context_manager_closes_connection(self, data_file, tmp_path):
        """The context manager yields a usable instance and closes it on exit."""
        with TailwindPlus(data_file, cache_dir=str(tmp_path)) as tp:
            assert tp.list_component_names()

        with pytest.raises(sqlite3.ProgrammingError), tp._reading() as db:
            db.execute("SELECT 1")

    def test_concurrent_reads(self, tailwind_plus_instance):
        """Calls from many threads at once, as FastMCP makes them, return what
        the same calls return one at a time."""
        calls = [
            (full_name, framework)
            for full_name in [
                "Application UI.Forms.Input Groups.Label with leading icon",
                "Application UI.Forms.Select Menus.Simple",
                "Application UI.Navigation.Breadcrumbs.Simple",
            ]
            for framework in (Framework.HTML, Framework.REACT)
        ] * 100

        def get(call):
            full_name, framework = call
            try:
                return tailwind_plus_instance.get_component_by_full_name(
                    full_name, framework, TailwindVersion.V4, Mode.LIGHT
                ).code
            except Exception as error:
                return type(error).__name__

        one_at_a_time = [get(call) for call in calls]
        with ThreadPoolExecutor(max_workers=16) as pool:
            concurrently = list(pool.map(get, calls))

        assert concurrently == one_at_a_time

    def test_connections_are_fixed_in_number(self, data_file, tmp_path, monkeypatch):
        """Calls from ever new threads, as FastMCP's worker threads come and
        go, reuse the connections opened with the cache."""
        connect_readonly = TailwindPlus._connect_readonly
        opened = []

        def counted_connect_readonly(cache_path):
            opened.append(cache_path)
            return connect_readonly(cache_path)

        monkeypatch.setattr(
            TailwindPlus, "_connect_readonly", staticmethod(counted_connect_readonly)
        )
        with TailwindPlus(data_file, cache_dir=str(tmp_path)) as tailwind_plus:
            connections_when_open = len(opened)
            for _ in range(50):
                thread = threading.Thread(
                    target=tailwind_plus.search_component_names, args=("email",)
                )
                thread.start()
                thread.join()

            assert len(opened) == connections_when_open

    @pytest.mark.parametrize(
        "change",
        [
            pytest.param(
                "removed",
                marks=pytest.mark.skipif(
                    sys.platform == "win32", reason="Windows removes no open file"
                ),
            ),
            "replaced",
        ],
    )
    def test_open_cache_survives_its_file_changing(
        self, data_file, sample_data, tmp_path, change
    ):
        """Another server may remove the cache, or rebuild it for a changed
        data file; an open instance keeps reading the cache it opened. Windows
        replaces no open file, so there the rebuild fails, naming the cause."""
        cache_dir = str(tmp_path / "cache")
        with TailwindPlus(data_file, cache_dir=cache_dir) as tailwind_plus:
            cache_path = TailwindPlus._get_cache_path(data_file, cache_dir)
            if change == "removed":
                os.remove(cache_path)
            else:
                del sample_data["tailwindplus"]["Ecommerce"]
                with open(data_file, "w") as file:
                    json.dump(sample_data, file)
                if sys.platform == "win32":
                    with pytest.raises(RuntimeError, match="another running server"):
                        TailwindPlus(data_file, cache_dir=cache_dir)
                else:
                    TailwindPlus(data_file, cache_dir=cache_dir).close()

            # A new thread, as FastMCP's worker threads come and go.
            with ThreadPoolExecutor(max_workers=1) as pool:
                found = pool.submit(tailwind_plus.search_component_names, "purchased")
                component = pool.submit(
                    tailwind_plus.get_component_by_full_name,
                    "Ecommerce.Product Lists.Simple",
                    Framework.HTML,
                    TailwindVersion.V4,
                    Mode.NONE,
                )
                assert found.result()
                assert component.result()

    @pytest.mark.skipif(sys.platform != "win32", reason="Windows UNC paths")
    def test_cache_on_a_unc_path(self, data_file, tmp_path):
        """A cache directory on a UNC path, as a redirected profile has, is
        built and read; it is reached here through the drive's admin share."""
        drive, rest = os.path.splitdrive(str(tmp_path))
        unc_tmp_path = rf"\\localhost\{drive.rstrip(':')}${rest}"
        if not os.path.isdir(unc_tmp_path):
            pytest.skip("The drive's admin share is not available")

        with TailwindPlus(
            data_file, cache_dir=os.path.join(unc_tmp_path, "cache")
        ) as tp:
            assert tp.list_component_names()

    def test_connection_is_read_only(self, tailwind_plus_instance):
        """The cache connection rejects writes but still serves reads."""
        with (
            pytest.raises(sqlite3.OperationalError),
            tailwind_plus_instance._reading() as db,
        ):
            db.execute("CREATE TABLE should_not_exist (x)")

        assert tailwind_plus_instance.list_component_names()

    def test_cache_is_reused(self, data_file, tmp_path):
        """Test that second instantiation reuses the cache (no re-parse)."""
        import os

        cache_dir = str(tmp_path / "cache")

        # First instantiation builds the cache
        TailwindPlus(data_file, cache_dir=cache_dir).close()
        cache_path = TailwindPlus._get_cache_path(data_file, cache_dir)
        first_mtime = os.stat(cache_path).st_mtime

        # Second instantiation should reuse
        with TailwindPlus(data_file, cache_dir=cache_dir) as instance2:
            second_mtime = os.stat(cache_path).st_mtime

            assert first_mtime == second_mtime
            assert instance2.version == "test-2025-07-15"
            assert len(instance2.list_component_names()) == 4

    def test_cache_rebuilds_on_data_change(self, sample_data, data_file, tmp_path):
        """Test that modified data file triggers cache rebuild."""
        import os
        import time

        cache_dir = str(tmp_path / "cache")

        # First instantiation builds the cache
        TailwindPlus(data_file, cache_dir=cache_dir).close()
        cache_path = TailwindPlus._get_cache_path(data_file, cache_dir)
        first_mtime = os.stat(cache_path).st_mtime

        # Modify the data file (change version)
        time.sleep(0.05)  # Ensure filesystem mtime changes
        sample_data["version"] = "test-2025-07-16-updated"
        with open(data_file, "w") as f:
            json.dump(sample_data, f)

        # Second instantiation should rebuild cache
        with TailwindPlus(data_file, cache_dir=cache_dir) as instance2:
            second_mtime = os.stat(cache_path).st_mtime

            assert second_mtime > first_mtime
            assert instance2.version == "test-2025-07-16-updated"

    def test_cache_staleness_detects_size_change(
        self, sample_data, data_file, tmp_path
    ):
        """Test that cache detects file size changes."""
        cache_dir = str(tmp_path / "cache")

        TailwindPlus(data_file, cache_dir=cache_dir).close()
        cache_path = TailwindPlus._get_cache_path(data_file, cache_dir)

        # The cache should not be stale
        assert not TailwindPlus._cache_is_stale(cache_path, data_file)

        # Write different-sized content (add extra whitespace to change size)
        with open(data_file, "w") as f:
            json.dump(sample_data, f, indent=4)

        # Now cache should be stale due to size change
        assert TailwindPlus._cache_is_stale(cache_path, data_file)

    @pytest.mark.parametrize("older_format", [None, "3"])
    def test_cache_from_older_format_is_stale(self, data_file, tmp_path, older_format):
        """A cache built before the current cache format is rebuilt, whether
        it records no format, as caches from 2.x do, or an older one."""
        cache_dir = str(tmp_path / "cache")
        TailwindPlus(data_file, cache_dir=cache_dir).close()
        cache_path = TailwindPlus._get_cache_path(data_file, cache_dir)

        db = sqlite3.connect(cache_path)
        db.execute("DELETE FROM metadata WHERE key = 'cache_format'")
        if older_format is not None:
            db.execute(
                "INSERT INTO metadata (key, value) VALUES ('cache_format', ?)",
                (older_format,),
            )
        db.commit()
        db.close()

        assert TailwindPlus._cache_is_stale(cache_path, data_file)

    def test_missing_cache_is_stale(self, data_file):
        """Test that a non-existent cache path is considered stale."""
        assert TailwindPlus._cache_is_stale("/nonexistent/path.db", data_file)


def _start_watching_child(alive: Connection) -> None:
    """Stand in for a server: start a child that exits with this process,
    then wait to be killed."""
    child = multiprocessing.get_context("spawn").Process(
        target=_watch_parent, args=(alive,)
    )
    child.start()
    alive.close()
    time.sleep(60)


def _watch_parent(alive: Connection) -> None:
    """Stand in for a cache build: exit with the parent, holding a connection
    whose other end reads the end of input once this process is gone."""
    tailwind_plus._exit_with_parent()
    alive.send("watching")
    time.sleep(60)


class TestBackgroundBuild:
    """Test building the cache in a separate process."""

    def test_build_process_exits_with_a_killed_server(self):
        """A process started for the build exits once the server that started
        it is killed outright, as its cache build would otherwise run on."""
        context = multiprocessing.get_context("spawn")
        alive, alive_sender = context.Pipe(duplex=False)
        server = context.Process(target=_start_watching_child, args=(alive_sender,))
        server.start()
        alive_sender.close()
        assert alive.recv() == "watching"

        server.kill()
        server.join()

        assert alive.poll(10)
        with pytest.raises(EOFError):
            alive.recv()

    @pytest.fixture
    def held_build(self, monkeypatch):
        """Make the server wait for the test's release before taking the build
        process's report that the cache is built."""
        release = threading.Event()
        receive_build_report = tailwind_plus._receive_build_report
        reports_received = []

        def held_receive_build_report(*args):
            reports_received.append(True)
            if len(reports_received) == 2:
                assert release.wait(timeout=10)
            return receive_build_report(*args)

        monkeypatch.setattr(
            tailwind_plus, "_receive_build_report", held_receive_build_report
        )
        return release

    def test_methods_wait_for_the_build(self, data_file, tmp_path, held_build):
        """The constructor returns while the cache builds, and methods wait
        for the build to finish."""
        tailwind_plus = TailwindPlus(
            data_file, cache_dir=str(tmp_path), build_in_background=True
        )
        opened = []
        tailwind_plus.call_when_open(lambda: opened.append(True))
        with ThreadPoolExecutor(max_workers=1) as pool:
            names = pool.submit(tailwind_plus.list_component_names)
            time.sleep(0.1)
            assert not names.done()
            assert opened == []

            held_build.set()

            assert len(names.result(timeout=10)) == 4
        assert opened == [True]
        tailwind_plus.close()

    def test_failing_callback_leaves_the_cache_open(
        self, data_file, tmp_path, held_build, caplog
    ):
        tailwind_plus = TailwindPlus(
            data_file, cache_dir=str(tmp_path), build_in_background=True
        )
        tailwind_plus.call_when_open(lambda: 1 / 0)
        held_build.set()

        assert len(tailwind_plus.list_component_names()) == 4
        tailwind_plus.close()

    def test_failed_build_is_raised_by_methods(self, sample_data, tmp_path, caplog):
        """A data file that is valid but cannot be built, here because a
        snippet has no preview, fails the build process, not the start."""
        snippets = sample_data["tailwindplus"]["Application UI"]["Forms"][
            "Select Menus"
        ]["Simple"]["snippets"]
        del snippets[0]["preview"]
        path = tmp_path / "no-preview.json"
        path.write_text(json.dumps(sample_data))

        tailwind_plus = TailwindPlus(
            str(path), cache_dir=str(tmp_path), build_in_background=True
        )
        opened = []
        tailwind_plus.call_when_open(lambda: opened.append(True))

        with pytest.raises(
            RuntimeError, match="could not be built: KeyError: 'preview'"
        ):
            tailwind_plus.search_component_names("email")
        assert "The TailwindPlus cache could not be built" in caplog.text
        assert opened == []

    def test_unsupported_data_file_raises_at_once(self, sample_data, tmp_path):
        """The data file is checked before the build starts in the
        background."""
        sample_data["downloader_version"] = "2.0.0"
        path = tmp_path / "old.json"
        path.write_text(json.dumps(sample_data))

        with pytest.raises(RuntimeError, match="ValueError: .*downloader version"):
            TailwindPlus(str(path), cache_dir=str(tmp_path), build_in_background=True)

    def test_build_errors_are_reported_as_text(self):
        """A JSON parse error carries the whole document it parsed; the
        report carries only the error's text."""

        class Reports:
            def send(self, report):
                self.sent = report

        reports = Reports()
        document = "{" + "x" * 1_000_000
        tailwind_plus._send_build_report(
            reports, json.JSONDecodeError("Expecting value", document, 1)
        )

        assert isinstance(reports.sent, RuntimeError)
        assert len(pickle.dumps(reports.sent)) < 1_000
        assert str(reports.sent).startswith("JSONDecodeError: Expecting value")

    def test_open_cache_calls_back_at_once(self, tailwind_plus_instance):
        opened = []
        tailwind_plus_instance.call_when_open(lambda: opened.append(True))
        assert opened == [True]


class TestErrorHandling:
    """Test error handling and suggestions functionality."""

    def test_component_not_found_error_raised(self, tailwind_plus_instance):
        """Test that ComponentNotFoundError is raised for non-existent components."""
        with pytest.raises(ComponentNotFoundError) as exc_info:
            tailwind_plus_instance.get_component_by_full_name(
                "nonexistent.component", Framework.HTML, TailwindVersion.V4, Mode.LIGHT
            )

        assert exc_info.value.component_name == "nonexistent.component"
        assert "Component `nonexistent.component` not found" in str(exc_info.value)

    def test_suggestions_for_component_name(self, tailwind_plus_instance):
        """Test the suggestions helper function."""
        # Test with a partial match that should find suggestions
        suggestions = tailwind_plus_instance._suggestions_for_component_name("Forms")
        assert len(suggestions) > 0
        assert all("Forms" in suggestion for suggestion in suggestions)

        # Test with no matches
        suggestions = tailwind_plus_instance._suggestions_for_component_name(
            "nonexistent"
        )
        assert len(suggestions) == 0

        # Test max_suggestions parameter
        suggestions = tailwind_plus_instance._suggestions_for_component_name(
            "Application", max_suggestions=2
        )
        assert len(suggestions) <= 2

    def test_suggestions_included_in_error(self, tailwind_plus_instance):
        """Test that suggestions are included in ComponentNotFoundError."""
        with pytest.raises(ComponentNotFoundError) as exc_info:
            tailwind_plus_instance.get_component_by_full_name(
                "Application.Forms.Input",
                Framework.HTML,
                TailwindVersion.V4,
                Mode.LIGHT,
            )

        error = exc_info.value
        assert error.component_name == "Application.Forms.Input"
        assert len(error.suggestions) > 0
        assert "Did you mean one of:" in str(error)

        # Verify suggestions contain relevant components
        suggestions_text = str(error)
        assert any(
            "Forms" in suggestions_text or "Application" in suggestions_text
            for _ in [True]
        )

    def test_suggestions_with_exact_partial_matches(self, tailwind_plus_instance):
        """Test suggestions work with exact partial component name matches."""
        with pytest.raises(ComponentNotFoundError) as exc_info:
            tailwind_plus_instance.get_component_by_full_name(
                "Application UI.Forms.Wrong Name",
                Framework.HTML,
                TailwindVersion.V4,
                Mode.LIGHT,
            )

        error = exc_info.value
        # Should suggest components that contain "Application UI" and "Forms"
        suggestions = error.suggestions
        assert len(suggestions) > 0
        assert any("Application UI.Forms" in suggestion for suggestion in suggestions)

    def test_no_suggestions_for_completely_invalid_name(self, tailwind_plus_instance):
        """Test that completely invalid names don't get suggestions."""
        with pytest.raises(ComponentNotFoundError) as exc_info:
            tailwind_plus_instance.get_component_by_full_name(
                "xyz.abc.def", Framework.HTML, TailwindVersion.V4, Mode.LIGHT
            )

        error = exc_info.value
        # Should have no suggestions for completely unrelated names
        assert len(error.suggestions) == 0
        assert "Did you mean" not in str(error)

    def test_get_component_preview_by_full_name(self, tailwind_plus_instance):
        """Test getting component preview."""
        preview = tailwind_plus_instance.get_component_preview_by_full_name(
            "Application UI.Forms.Input Groups.Label with leading icon",
            Framework.HTML,
            TailwindVersion.V4,
            Mode.LIGHT,
        )

        assert isinstance(preview, str)
        assert "Email input preview" in preview

    def test_get_component_preview_by_full_name_not_exists(
        self, tailwind_plus_instance
    ):
        """Test getting preview for non-existent component."""
        with pytest.raises(ComponentNotFoundError) as exc_info:
            tailwind_plus_instance.get_component_preview_by_full_name(
                "nonexistent.component", Framework.HTML, TailwindVersion.V4, Mode.LIGHT
            )

        assert exc_info.value.component_name == "nonexistent.component"

    def test_get_component_react_variant(self, tailwind_plus_instance):
        """Test getting React variant of a component."""
        result = tailwind_plus_instance.get_component_by_full_name(
            "Application UI.Forms.Input Groups.Label with leading icon",
            Framework.REACT,
            TailwindVersion.V4,
            Mode.LIGHT,
        )

        assert result.framework == Framework.REACT
        assert result.language == Language.JSX
        assert (
            "Email input React preview"
            in tailwind_plus_instance.get_component_preview_by_full_name(
                "Application UI.Forms.Input Groups.Label with leading icon",
                Framework.REACT,
                TailwindVersion.V4,
                Mode.LIGHT,
            )
        )


class TestComponentNameLevels:
    """Test listing the name levels below a parent."""

    @pytest.mark.parametrize(
        ("parent_levels", "expected"),
        [
            ([], ["Application UI", "Ecommerce"]),
            (["Application UI"], ["Forms", "Navigation"]),
            (["Application UI", "Forms"], ["Input Groups", "Select Menus"]),
            (["Application UI", "Forms", "Select Menus"], ["Simple"]),
            (["Marketing"], []),
        ],
    )
    def test_levels_below_parent(self, tailwind_plus_instance, parent_levels, expected):
        assert tailwind_plus_instance.component_name_levels(parent_levels) == expected


class TestModeValidation:
    """Test mode validation logic for eCommerce vs non-eCommerce components."""

    def test_modes_for_product(self):
        """eCommerce components support only 'none'; all others support the
        three themed modes."""
        assert TailwindPlus.modes_for_product("Ecommerce") == [Mode.NONE]
        assert TailwindPlus.modes_for_product("Marketing") == [
            Mode.LIGHT,
            Mode.DARK,
            Mode.SYSTEM,
        ]

    def test_ecommerce_component_with_valid_mode(self, tailwind_plus_instance):
        """Test that eCommerce components work with Mode.NONE."""
        component = tailwind_plus_instance.get_component_by_full_name(
            "Ecommerce.Product Lists.Simple",
            Framework.HTML,
            TailwindVersion.V4,
            Mode.NONE,
        )

        assert component.mode == Mode.NONE
        assert component.full_name == "Ecommerce.Product Lists.Simple"
        assert (
            "Product list preview"
            in tailwind_plus_instance.get_component_preview_by_full_name(
                "Ecommerce.Product Lists.Simple",
                Framework.HTML,
                TailwindVersion.V4,
                Mode.NONE,
            )
        )

    def test_ecommerce_component_with_invalid_mode_light(self, tailwind_plus_instance):
        """Test that eCommerce components reject Mode.LIGHT."""
        with pytest.raises(ValueError) as exc_info:
            tailwind_plus_instance.get_component_by_full_name(
                "Ecommerce.Product Lists.Simple",
                Framework.HTML,
                TailwindVersion.V4,
                Mode.LIGHT,
            )

        error_msg = str(exc_info.value)
        assert (
            "eCommerce component 'Ecommerce.Product Lists.Simple' must use mode='none'"
            in error_msg
        )
        assert "Got mode='light'" in error_msg
        assert "eCommerce components only support mode='none'" in error_msg

    def test_ecommerce_component_with_invalid_mode_dark(self, tailwind_plus_instance):
        """Test that eCommerce components reject Mode.DARK."""
        with pytest.raises(ValueError) as exc_info:
            tailwind_plus_instance.get_component_by_full_name(
                "Ecommerce.Product Lists.Simple",
                Framework.HTML,
                TailwindVersion.V4,
                Mode.DARK,
            )

        error_msg = str(exc_info.value)
        assert (
            "eCommerce component 'Ecommerce.Product Lists.Simple' must use mode='none'"
            in error_msg
        )
        assert "Got mode='dark'" in error_msg
        assert "eCommerce components only support mode='none'" in error_msg

    def test_ecommerce_component_with_invalid_mode_system(self, tailwind_plus_instance):
        """Test that eCommerce components reject Mode.SYSTEM."""
        with pytest.raises(ValueError) as exc_info:
            tailwind_plus_instance.get_component_by_full_name(
                "Ecommerce.Product Lists.Simple",
                Framework.HTML,
                TailwindVersion.V4,
                Mode.SYSTEM,
            )

        error_msg = str(exc_info.value)
        assert (
            "eCommerce component 'Ecommerce.Product Lists.Simple' must use mode='none'"
            in error_msg
        )
        assert "Got mode='system'" in error_msg
        assert "eCommerce components only support mode='none'" in error_msg

    def test_non_ecommerce_component_with_invalid_mode(self, tailwind_plus_instance):
        """Test that non-eCommerce components reject Mode.NONE."""
        with pytest.raises(ValueError) as exc_info:
            tailwind_plus_instance.get_component_by_full_name(
                "Application UI.Forms.Input Groups.Label with leading icon",
                Framework.HTML,
                TailwindVersion.V4,
                Mode.NONE,
            )

        error_msg = str(exc_info.value)
        assert (
            "Component 'Application UI.Forms.Input Groups.Label with leading icon' cannot use mode='none'"
            in error_msg
        )
        assert "Got mode='none'" in error_msg
        assert (
            "Application UI and Marketing components support modes: 'light', 'dark', 'system'"
            in error_msg
        )

    def test_ecommerce_preview_with_invalid_mode(self, tailwind_plus_instance):
        """Test that eCommerce preview components reject non-NONE modes."""
        with pytest.raises(ValueError) as exc_info:
            tailwind_plus_instance.get_component_preview_by_full_name(
                "Ecommerce.Product Lists.Simple",
                Framework.HTML,
                TailwindVersion.V4,
                Mode.LIGHT,
            )

        error_msg = str(exc_info.value)
        assert (
            "eCommerce component 'Ecommerce.Product Lists.Simple' must use mode='none'"
            in error_msg
        )
        assert "Got mode='light'" in error_msg
        assert "eCommerce components only support mode='none'" in error_msg

    def test_non_ecommerce_preview_with_invalid_mode(self, tailwind_plus_instance):
        """Test that non-eCommerce preview components reject Mode.NONE."""
        with pytest.raises(ValueError) as exc_info:
            tailwind_plus_instance.get_component_preview_by_full_name(
                "Application UI.Forms.Input Groups.Label with leading icon",
                Framework.HTML,
                TailwindVersion.V4,
                Mode.NONE,
            )

        error_msg = str(exc_info.value)
        assert (
            "Component 'Application UI.Forms.Input Groups.Label with leading icon' cannot use mode='none'"
            in error_msg
        )
        assert "Got mode='none'" in error_msg
        assert (
            "Application UI and Marketing components support modes: 'light', 'dark', 'system'"
            in error_msg
        )


class TestErrorMessageConsistency:
    """Test that error messages are consistent across different methods and client-friendly."""

    def test_error_message_format_contains_client_friendly_strings(
        self, tailwind_plus_instance
    ):
        """Test that error messages contain client-friendly 'mode=' format."""
        with pytest.raises(ValueError) as exc_info:
            tailwind_plus_instance.get_component_by_full_name(
                "Ecommerce.Product Lists.Simple",
                Framework.HTML,
                TailwindVersion.V4,
                Mode.LIGHT,
            )

        error_msg = str(exc_info.value)
        assert "mode='none'" in error_msg
        assert "mode='light'" in error_msg
        assert "Mode.NONE" not in error_msg  # Should not contain enum representation

    def test_preview_and_main_method_consistent_error_messages(
        self, tailwind_plus_instance
    ):
        """Test that preview and main methods have consistent error messages."""
        # Test main method
        with pytest.raises(ValueError) as main_exc_info:
            tailwind_plus_instance.get_component_by_full_name(
                "Ecommerce.Product Lists.Simple",
                Framework.HTML,
                TailwindVersion.V4,
                Mode.SYSTEM,
            )

        # Test preview method
        with pytest.raises(ValueError) as preview_exc_info:
            tailwind_plus_instance.get_component_preview_by_full_name(
                "Ecommerce.Product Lists.Simple",
                Framework.HTML,
                TailwindVersion.V4,
                Mode.SYSTEM,
            )

        main_error = str(main_exc_info.value)
        preview_error = str(preview_exc_info.value)

        # Both should have the same format
        # Both should have the same format with improved error messages
        assert (
            "eCommerce component 'Ecommerce.Product Lists.Simple' must use mode='none'"
            in main_error
        )
        assert "Got mode='system'" in main_error
        assert "eCommerce components only support mode='none'" in main_error

        assert (
            "eCommerce component 'Ecommerce.Product Lists.Simple' must use mode='none'"
            in preview_error
        )
        assert "Got mode='system'" in preview_error
        assert "eCommerce components only support mode='none'" in preview_error

    def test_all_validation_paths_use_client_friendly_format(
        self, tailwind_plus_instance
    ):
        """Test that all validation error paths use client-friendly mode format."""
        test_cases = [
            # (method, component_name, args, expected_mode_in_error)
            (
                "get_component_by_full_name",
                "Ecommerce.Product Lists.Simple",
                (Framework.HTML, TailwindVersion.V4, Mode.DARK),
                "dark",
            ),
            (
                "get_component_preview_by_full_name",
                "Ecommerce.Product Lists.Simple",
                (Framework.HTML, TailwindVersion.V4, Mode.LIGHT),
                "light",
            ),
        ]

        for method_name, component_name, args, expected_mode in test_cases:
            method = getattr(tailwind_plus_instance, method_name)

            with pytest.raises(ValueError) as exc_info:
                method(component_name, *args)

            error_msg = str(exc_info.value)

            # All should use client-friendly format
            assert "mode='none'" in error_msg
            assert f"mode='{expected_mode}'" in error_msg
            assert "Mode.NONE" not in error_msg  # No enum representation
            assert "Mode.LIGHT" not in error_msg
            assert "Mode.DARK" not in error_msg
            assert "Mode.SYSTEM" not in error_msg
