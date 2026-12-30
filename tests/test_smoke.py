import os
import tempfile
import py_compile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_python_files_compile():
    py_files = [
        p for p in ROOT.rglob("*.py")
        if "tests" not in p.parts
    ]
    assert py_files
    for path in py_files:
        py_compile.compile(str(path), doraise=True)


def test_storage_traversal_guard():
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["SQLITE_PATH"] = str(Path(tmp) / "test.db")
        from storage import StorageBackend
        st = StorageBackend(local_dir=str(Path(tmp) / "shots"))
        assert st.read_local("../secret.txt") is None
        assert st.read_local("bad\x00name.png") is None
        saved = st.save_bytes(b"hello", ext="png")
        assert st.read_local(saved) == b"hello"
