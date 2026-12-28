#!/usr/bin/env python3
"""Check what the weekly dependency update changed, before it becomes a PR.

The changes come from an agent, and from builds that ran new versions of plugins, so nothing they
say about themselves is trusted. This compares the staged changes with HEAD and refuses anything a
dependency update has no business changing. Changes to tests are allowed, since an update can break
one, but they're printed so that the PR can open with them.

Used by .github/workflows/dependency-updates.yml, which runs its own copy from main.
"""

import re
import subprocess
import sys

METADATA = "gradle/verification-metadata.xml"
CATALOGUE = "gradle/libs.versions.toml"
# settings.gradle.kts isn't here: it says which repositories libraries come from.
ALLOWED = re.compile(
    r"gradle/(libs\.versions\.toml|verification-metadata\.xml|wrapper/gradle-wrapper\.(jar|properties))"
    r"|gradlew|gradlew\.bat|build\.gradle\.kts"
    r"|(androidApp|shared)/([^/]+/)*[^/]+\.(kt|gradle\.kts)"
)
TEST = re.compile(r"(^|/)([a-z]\w*Test|test|androidTest)/")
FILE_LIST_LINE = re.compile(
    r" *<(/?components|component [^<>]*|/component|artifact [^<>]*|/artifact|sha256 [^<>]*|/sha256)>"
)


def git(*args):
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout


def changes():
    """(mode, status, path) for each staged file."""
    fields = git("diff", "--cached", "--no-renames", "--no-ext-diff", "--raw", "-z", "HEAD").split("\0")
    return [(info.split()[1], info.split()[4], path) for info, path in zip(fields[::2], fields[1::2])]


def metadata_settings(xml):
    """Everything but the list of files: what Gradle verifies, and what it trusts without checking."""
    return [line for line in xml.splitlines() if not FILE_LIST_LINE.fullmatch(line)]


def checksums(xml):
    found, component, artifact = {}, None, None
    for line in xml.splitlines():
        if m := re.search(r'<component group="([^"]*)" name="([^"]*)" version="([^"]*)"', line):
            component = ":".join(m.groups())
        elif m := re.search(r'<artifact name="([^"]*)"', line):
            artifact = m.group(1)
        elif m := re.search(r'<sha256 value="([^"]*)"', line):
            found.setdefault((component, artifact), set()).add(m.group(1))
    return found


def sdk_levels(toml):
    return sorted(line.strip() for line in toml.splitlines() if re.match(r"\s*android-\w*Sdk\b", line))


def problems(changed, old_xml, new_xml, old_toml, new_toml):
    found = []
    for mode, status, path in changed:
        if not ALLOWED.fullmatch(path):
            found.append(f"{path}: not a file a dependency update may change")
        elif mode not in ("000000", "100644", "100755"):
            found.append(f"{path}: a link or another special file")
        elif status == "D":
            found.append(f"{path}: deleted")
    if metadata_settings(old_xml) != metadata_settings(new_xml):
        found.append(f"{METADATA}: its settings changed, not only the list of files")
    old, new = checksums(old_xml), checksums(new_xml)
    for key in sorted(old.keys() & new.keys()):
        if old[key] != new[key]:
            found.append(f"{METADATA}: the checksum of {key[0]} {key[1]} changed")
    if sdk_levels(old_toml) != sdk_levels(new_toml):
        found.append(f"{CATALOGUE}: an Android SDK level changed")
    return found


def main():
    changed = changes()
    found = problems(
        changed,
        git("show", f"HEAD:{METADATA}"), git("show", f":{METADATA}"),
        git("show", f"HEAD:{CATALOGUE}"), git("show", f":{CATALOGUE}"),
    )
    for problem in found:
        print(f"::error::{problem}", file=sys.stderr)
    if found:
        return 1
    tests = [path for _, _, path in changed if TEST.search(path)]
    if tests:
        print("> **This update changes tests**, which the workflow found by itself:")
        print("\n".join(f"> - `{path}`" for path in tests) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
