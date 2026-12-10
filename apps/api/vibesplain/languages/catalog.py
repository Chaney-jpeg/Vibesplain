"""A curated file-to-grammar registry; grammar loading is always cache-only at runtime."""

from dataclasses import dataclass
from pathlib import PurePosixPath


@dataclass(frozen=True, slots=True)
class LanguageSpec:
    id: str
    label: str
    grammar: str
    extensions: tuple[str, ...]
    category: str = "source"


LANGUAGES: tuple[LanguageSpec, ...] = (
    LanguageSpec("python", "Python", "python", (".py", ".pyi", ".pyw")),
    LanguageSpec("javascript", "JavaScript", "javascript", (".js", ".jsx", ".mjs", ".cjs")),
    LanguageSpec("typescript", "TypeScript", "typescript", (".ts", ".mts", ".cts")),
    LanguageSpec("tsx", "TSX", "tsx", (".tsx",)),
    LanguageSpec("java", "Java", "java", (".java",)),
    LanguageSpec("go", "Go", "go", (".go",)),
    LanguageSpec("rust", "Rust", "rust", (".rs",)),
    LanguageSpec("c", "C", "c", (".c", ".h")),
    LanguageSpec("cpp", "C++", "cpp", (".cc", ".cpp", ".cxx", ".hpp", ".hh", ".hxx")),
    LanguageSpec("csharp", "C#", "csharp", (".cs", ".csx")),
    LanguageSpec("ruby", "Ruby", "ruby", (".rb", ".rake")),
    LanguageSpec("php", "PHP", "php", (".php", ".phtml")),
    LanguageSpec("swift", "Swift", "swift", (".swift",)),
    LanguageSpec("kotlin", "Kotlin", "kotlin", (".kt", ".kts")),
    LanguageSpec("scala", "Scala", "scala", (".scala", ".sc")),
    LanguageSpec("bash", "Bash", "bash", (".sh", ".bash")),
    LanguageSpec("powershell", "PowerShell", "powershell", (".ps1", ".psm1", ".psd1")),
    LanguageSpec("sql", "SQL", "sql", (".sql",), "data"),
    LanguageSpec("html", "HTML", "html", (".html", ".htm"), "markup"),
    LanguageSpec("css", "CSS", "css", (".css",), "markup"),
    LanguageSpec("scss", "SCSS", "scss", (".scss",), "markup"),
    LanguageSpec("json", "JSON", "json", (".json",), "config"),
    LanguageSpec("yaml", "YAML", "yaml", (".yaml", ".yml"), "config"),
    LanguageSpec("toml", "TOML", "toml", (".toml",), "config"),
    LanguageSpec("xml", "XML", "xml", (".xml", ".xsd", ".xsl", ".svg"), "markup"),
    LanguageSpec("hcl", "HCL / Terraform", "hcl", (".hcl", ".tf", ".tfvars"), "config"),
    LanguageSpec("dockerfile", "Dockerfile", "dockerfile", (), "config"),
    LanguageSpec("vue", "Vue", "vue", (".vue",), "markup"),
    LanguageSpec("svelte", "Svelte", "svelte", (".svelte",), "markup"),
    LanguageSpec("elixir", "Elixir", "elixir", (".ex", ".exs")),
    LanguageSpec("erlang", "Erlang", "erlang", (".erl", ".hrl")),
    LanguageSpec("clojure", "Clojure", "clojure", (".clj", ".cljs", ".cljc", ".edn")),
    LanguageSpec("haskell", "Haskell", "haskell", (".hs", ".lhs")),
    LanguageSpec("lua", "Lua", "lua", (".lua",)),
    LanguageSpec("r", "R", "r", (".r", ".R")),
    LanguageSpec("dart", "Dart", "dart", (".dart",)),
    LanguageSpec("objective_c", "Objective-C", "objc", (".m", ".mm")),
    LanguageSpec("ocaml", "OCaml", "ocaml", (".ml", ".mli")),
    LanguageSpec("perl", "Perl", "perl", (".pl", ".pm", ".t")),
    LanguageSpec("fortran", "Fortran", "fortran", (".f", ".f90", ".f95", ".f03")),
    LanguageSpec("markdown", "Markdown", "markdown", (".md", ".markdown"), "docs"),
    LanguageSpec("make", "Make", "make", (".mk",), "config"),
)

LANGUAGE_BY_ID = {language.id: language for language in LANGUAGES}
LANGUAGE_BY_GRAMMAR = {language.grammar: language for language in LANGUAGES}
EXTENSION_TO_LANGUAGE = {
    extension.lower(): language
    for language in LANGUAGES
    for extension in language.extensions
}
SPECIAL_FILENAMES = {
    "dockerfile": LANGUAGE_BY_ID["dockerfile"],
    "containerfile": LANGUAGE_BY_ID["dockerfile"],
    "makefile": LANGUAGE_BY_ID["make"],
    "gnumakefile": LANGUAGE_BY_ID["make"],
    "readme": LANGUAGE_BY_ID["markdown"],
}


def detect_language(path: str) -> LanguageSpec | None:
    """Resolve a repository-relative path through the curated registry."""
    name = PurePosixPath(path).name.lower()
    if name in SPECIAL_FILENAMES:
        return SPECIAL_FILENAMES[name]
    return EXTENSION_TO_LANGUAGE.get(PurePosixPath(name).suffix.lower())
