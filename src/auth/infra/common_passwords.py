"""The local list of common and breached passwords (S9.4).

`data/common-passwords.txt.gz` holds the normalized passwords of SecLists'
lists (MIT; source, commit and checksums in `data/README.md`), built with
`python -m scripts.common_passwords`. `data/common-passwords-ec.txt` adds the
words of Ecuador and of the trade that those lists lack, kept by hand. Both
are read once per process, the first time a password is set."""

import functools
import gzip
from pathlib import Path

from wireup import injectable

from src.auth.app.services.common_passwords import CommonPasswords
from src.auth.domain.passwords import normalize

DATA = Path(__file__).parent / "data"
LIST_FILE = DATA / "common-passwords.txt.gz"
LOCAL_FILE = DATA / "common-passwords-ec.txt"


@functools.cache
def _passwords() -> frozenset[str]:
    with gzip.open(LIST_FILE, "rt", encoding="utf-8") as listed:
        passwords = {line.strip() for line in listed}
    for line in LOCAL_FILE.read_text(encoding="utf-8").splitlines():
        word = line.split("#", 1)[0].strip()
        if word:
            passwords.add(normalize(word))
    passwords.discard("")
    return frozenset(passwords)


@injectable(lifetime="singleton", as_type=CommonPasswords)
class LocalCommonPasswords(CommonPasswords):
    def __contains__(self, normalized: object) -> bool:
        return normalized in _passwords()
