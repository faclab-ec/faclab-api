"""Builds src/auth/infra/data/common-passwords.txt.gz from password lists (S9.4).

    python -m scripts.common_passwords <list.txt> [<list.txt> ...]

Each list has one password per line (SecLists' format). They are normalized
like the policy compares them (no accents, lowercase), the ones shorter than
4 characters dropped (no password of the policy is that short, nor is the
core the policy looks up), and written sorted and without repeats. Record the
source, commit and checksums of the lists in src/auth/infra/data/README.md.
"""

import gzip
import sys
from pathlib import Path

from src.auth.domain.passwords import CONTEXT_WORD_MIN_LENGTH, normalize
from src.auth.infra.common_passwords import LIST_FILE


def build(sources: list[Path], target: Path = LIST_FILE) -> int:
    passwords: set[str] = set()
    for source in sources:
        for line in source.read_text(encoding="utf-8", errors="ignore").splitlines():
            password = normalize(line.strip())
            if len(password) >= CONTEXT_WORD_MIN_LENGTH:
                passwords.add(password)
    # mtime 0: the same lists give the same bytes
    with gzip.GzipFile(target, "wb", mtime=0) as out:
        out.write("".join(f"{p}\n" for p in sorted(passwords)).encode("utf-8"))
    return len(passwords)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    count = build([Path(arg) for arg in sys.argv[1:]])
    print(f"{count} passwords written to {LIST_FILE}")
