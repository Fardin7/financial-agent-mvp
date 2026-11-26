import pytest

import app


@pytest.fixture(autouse=True)
def isolate_alpaca_file(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "LOCAL_ENV", tmp_path / ".env")
