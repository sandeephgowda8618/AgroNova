"""AGN-DOC-20 §10: model files are checked against their SHA-256 values before loading."""
import json

import pytest
from agn_common import model_integrity as mi


def install(tmp_path, name="m"):
    d = tmp_path / name
    (d / "sub").mkdir(parents=True)
    (d / "model.onnx").write_bytes(b"weights")
    (d / "sub" / "tok.json").write_text("{}")
    (d / "MANIFEST.json").write_text(json.dumps({"model_id": name, "installed_sha256": mi.record(d)}))
    return d


def test_untouched_install_verifies(tmp_path):
    d = install(tmp_path)
    assert mi.verify_model(d)["model_id"] == "m"
    (d / "__pycache__").mkdir()
    (d / "__pycache__" / "x.pyc").write_bytes(b"compiled")  # written by trust_remote_code imports: ignored
    assert mi.verify_model(install(tmp_path, "m2"))


@pytest.mark.parametrize("tamper, word", [
    (lambda d: (d / "model.onnx").write_bytes(b"evil"), "changed model.onnx"),
    (lambda d: (d / "sub" / "tok.json").unlink(), "missing sub/tok.json"),
    (lambda d: (d / "modeling_evil.py").write_text("import os"), "unlisted modeling_evil.py"),
])
def test_tampered_install_is_refused(tmp_path, tamper, word):
    d = install(tmp_path)
    tamper(d)
    with pytest.raises(mi.ModelIntegrityError, match=word):
        mi.verify_model(d)


def test_manifest_without_hashes_is_refused(tmp_path):
    d = tmp_path / "old"
    d.mkdir()
    (d / "MANIFEST.json").write_text(json.dumps({"model_id": "old"}))
    with pytest.raises(mi.ModelIntegrityError, match="--record-hashes old"):
        mi.verify_model(d)
    with pytest.raises(mi.ModelIntegrityError, match="no MANIFEST"):
        mi.verify_model(tmp_path / "none")


def test_single_file_checksum(tmp_path):
    f = tmp_path / "model.onnx"
    f.write_bytes(b"w")
    mi.verify_file(f, mi.file_sha256(f))
    with pytest.raises(mi.ModelIntegrityError):
        mi.verify_file(f, "0" * 64)
    with pytest.raises(mi.ModelIntegrityError):
        mi.verify_file(f, "")
