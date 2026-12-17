import sys
import uuid

import pytest

from app.core import variables

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Credential Manager khusus Windows")


@pytest.fixture
def macro_id():
    mid = f"pytest-{uuid.uuid4().hex}"
    yield mid
    for name in ("pw", "pw2", "kosong"):
        variables.delete_secret(mid, name)


def test_set_get_delete_secret(macro_id):
    assert variables.get_secret(macro_id, "pw") is None
    variables.set_secret(macro_id, "pw", "rahasia ñ 123")
    assert variables.get_secret(macro_id, "pw") == "rahasia ñ 123"
    variables.set_secret(macro_id, "pw", "baru")
    assert variables.get_secret(macro_id, "pw") == "baru"
    variables.delete_secret(macro_id, "pw")
    assert variables.get_secret(macro_id, "pw") is None
    variables.delete_secret(macro_id, "pw")  # menghapus yang tidak ada tidak error


def test_empty_secret(macro_id):
    variables.set_secret(macro_id, "kosong", "")
    assert variables.get_secret(macro_id, "kosong") == ""


def test_rename_and_copy_secret(macro_id):
    variables.set_secret(macro_id, "pw", "abc")
    variables.rename_secret(macro_id, "pw", "pw2")
    assert variables.get_secret(macro_id, "pw") is None
    assert variables.get_secret(macro_id, "pw2") == "abc"
    other = f"{macro_id}-copy"
    try:
        assert variables.copy_secret(macro_id, other, "pw2")
        assert variables.get_secret(other, "pw2") == "abc"
    finally:
        variables.delete_secret(other, "pw2")
