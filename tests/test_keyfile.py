"""The user-only install-key file used by the Claude Desktop extension."""

import os
import stat

from yoraito_core.secretstore import MemorySecretStore

from yoraito_sync import keyfile
from yoraito_sync.daemon import Services
from yoraito_sync.settings import Settings


def test_services_writes_the_key_file_with_user_only_mode(monkeypatch, tmp_path):
    monkeypatch.setenv("YORAITO_HOME", str(tmp_path))
    services = Services(settings=Settings(port=8765, sync_interval_minutes=0),
                        secrets=MemorySecretStore(), store=None, http=None)
    key = services.install_key()
    assert keyfile.read() == key
    if os.name != "nt":  # Windows inherits the user's profile ACL; chmod does not set POSIX bits.
        mode = stat.S_IMODE(os.stat(keyfile.path()).st_mode)
        assert mode == 0o600


def test_reading_a_missing_file_is_none(monkeypatch, tmp_path):
    monkeypatch.setenv("YORAITO_HOME", str(tmp_path))
    assert keyfile.read() is None
