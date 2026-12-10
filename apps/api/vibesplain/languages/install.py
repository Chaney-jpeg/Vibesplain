"""Build-time grammar provisioning. This is never called while analyzing a repo."""

from .catalog import LANGUAGES


def main() -> None:
    # The language names are a reviewed code-owned allowlist, never derived from
    # repository filenames. The worker uses cache-only lookups at runtime.
    from tree_sitter_language_pack import download, manifest_languages

    grammars = sorted({item.grammar for item in LANGUAGES})
    available = set(manifest_languages())
    supported = [grammar for grammar in grammars if grammar in available]
    unsupported = sorted(set(grammars) - available)
    if unsupported:
        print(f"Skipping grammars absent from the installed pack manifest: {', '.join(unsupported)}")
    downloaded = download(supported)
    print(f"Provisioned {downloaded} Tree-sitter grammars for Vibesplain")


if __name__ == "__main__":
    main()
