import pytest


@pytest.fixture(autouse=True)
def _own_library_folder(tmp_path_factory, monkeypatch):
    """Tests never see the libraries a developer added or downloaded on this machine."""
    monkeypatch.setenv("AMLBRIDGE_LIBRARIES", str(tmp_path_factory.mktemp("user-libraries")))
