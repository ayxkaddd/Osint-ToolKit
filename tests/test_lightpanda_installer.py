"""An incomplete or modified download must not replace the installed browser."""
import hashlib
import io
import json

import pytest

from scripts import install_lightpanda as installer


@pytest.mark.parametrize("corrupt", [False, True])
def test_official_asset_digest_is_required_before_atomic_install(tmp_path, monkeypatch, corrupt):
    payload = b"fixture-browser-binary"
    digest = hashlib.sha256(payload).hexdigest()
    metadata = {"tag_name": "1.0.10", "assets": [{"name": "lightpanda-x86_64-linux",
        "size": len(payload), "digest": "sha256:" + ("0" * 64 if corrupt else digest),
        "browser_download_url": "https://github.com/lightpanda-io/browser/releases/download/1.0.10/lightpanda-x86_64-linux"}]}
    calls = []

    def download(request, **kwargs):
        calls.append(request.full_url)
        return io.BytesIO(json.dumps(metadata).encode() if len(calls) == 1 else payload)

    monkeypatch.setattr(installer, "urlopen", download)
    monkeypatch.setattr(installer.platform, "system", lambda: "Linux")
    monkeypatch.setattr(installer.platform, "machine", lambda: "x86_64")
    dest = tmp_path / "lightpanda"
    dest.write_bytes(b"old-browser")
    if corrupt:
        with pytest.raises(ValueError, match="digest"):
            installer.install("1.0.10", dest)
        assert dest.read_bytes() == b"old-browser"
    else:
        installer.install("1.0.10", dest)
        assert dest.read_bytes() == payload and dest.stat().st_mode & 0o111
    assert len(calls) == 2 and list(tmp_path.iterdir()) == [dest]


def test_release_version_cannot_change_the_metadata_path(tmp_path):
    with pytest.raises(ValueError, match="version"):
        installer.install("../another-repo", tmp_path / "lightpanda")
