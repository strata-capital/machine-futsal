"""Exercise production wiring with the actual pinned Hub exception classes."""
from types import SimpleNamespace
import pytest
import huggingface_hub
from huggingface_hub.errors import EntryNotFoundError, LocalEntryNotFoundError
from machine import storage


@pytest.mark.parametrize("operation", ["daily", "settlement"])
@pytest.mark.parametrize("error_type", [EntryNotFoundError, LocalEntryNotFoundError])
def test_production_hub_missing_file(operation, error_type, monkeypatch):
    monkeypatch.setenv("HF_TOKEN", "test-token")
    api = SimpleNamespace(repo_info=lambda *a, **kw: SimpleNamespace(private=True, sha="revision"))
    monkeypatch.setattr(huggingface_hub, "HfApi", lambda **kw: api)

    def download(*args, **kwargs):
        raise error_type("test missing file")

    monkeypatch.setattr(huggingface_hub, "hf_hub_download", download)
    monkeypatch.setattr(storage, "Projection", lambda: None)

    def production(op, now, daily, settle, scoreboard, hub, projection, path, parameter_cycle):
        assert callable(parameter_cycle)
        assert op == operation
        if error_type is LocalEntryNotFoundError:
            with pytest.raises(LocalEntryNotFoundError):
                hub.load(path)
            assert not path.exists()
        else:
            hub.load(path)
            assert path.read_bytes() == b""
        return 0

    monkeypatch.setattr(storage, "production", production)
    assert storage.run_production(operation, None, None, None, None) == 0
