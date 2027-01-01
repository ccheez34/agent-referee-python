"""A folder that can't be synced doesn't stop a paid request once the proof is safely written; a real I/O error does."""

import errno
import json
import os
import stat

import pytest

from agent_referee_client import FileProofStore

pytestmark = pytest.mark.skipif(os.name != "posix", reason="a folder is synced on POSIX systems only")


@pytest.fixture
def store_where(tmp_path, monkeypatch):
    """A store in a folder whose sync answers with this error."""
    real = os.fsync

    def make(code):
        def fsync(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                raise OSError(code, os.strerror(code))
            return real(fd)

        monkeypatch.setattr(os, "fsync", fsync)
        return FileProofStore(str(tmp_path / "proofs"))

    return make


@pytest.mark.parametrize("code", [errno.EINVAL, errno.EACCES, errno.EBADF, errno.ENOTSUP, errno.ENOSYS])
def test_a_folder_that_cannot_be_synced_is_no_reason_to_stop(store_where, tmp_path, code):
    store_where(code).save("k1", "proof-1", {"match_id": "m1", "seat": "alpha"})
    files = list((tmp_path / "proofs").iterdir())
    assert len(files) == 1 and json.loads(files[0].read_text())["proof"] == "proof-1"


@pytest.mark.parametrize("code", [errno.EIO, errno.ENOSPC])
def test_a_real_error_on_the_folder_still_stops_it(store_where, code):
    with pytest.raises(OSError) as e:
        store_where(code).save("k1", "proof-1")
    assert e.value.errno == code
