"""The canonical legal copy cannot change without a deliberate hash update."""

from hashlib import sha256
from pathlib import Path

import pytest

COPY_DIR = Path(__file__).resolve().parent.parent / "assets" / "legal"
# Independent baselines of the canonical legal copy. The frontend regenerates its
# prerendered legal sources from these fragments, so regenerating cannot bless a
# legal-text change: an intended edit updates the hash in the same change.
LEGAL_COPY_SHA256 = {
    "terms": "461b828d83e25ccc405112b926369ddcea8f11273b2e1fa1b832837c10bbc236",
    "privacy": "3a4ad888deed4009e4cf163db84a6e7f23968959e8123abcecf28558f0cc72dd",
}


@pytest.mark.parametrize("name", LEGAL_COPY_SHA256)
def test_legal_copy_remains_byte_for_byte_identical(name):
    source = (COPY_DIR / f"{name}.html").read_bytes()
    assert sha256(source).hexdigest() == LEGAL_COPY_SHA256[name]
