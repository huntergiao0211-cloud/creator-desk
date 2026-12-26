from datetime import timedelta
from pathlib import Path
import sqlite3

from app.auth import service
from app.models.token import TikTokToken, utc_now
from cryptography.fernet import Fernet


class FakeRefresh:
    def __init__(self): self.calls = []
    def refresh_access_token(self, value):
        self.calls.append(value)
        return {"access_token": "new-" + value, "refresh_token": "rotated-" + value,
                "expires_in": 86400, "refresh_expires_in": 31536000}


def _seed(path: str, open_id: str, expiring: bool):
    now = utc_now()
    service.save_token(TikTokToken(open_id=open_id, access_token="a-" + open_id,
        refresh_token="r-" + open_id, access_token_expires_at=now + (timedelta(minutes=1) if expiring else timedelta(hours=1)),
        refresh_token_expires_at=now + timedelta(days=30), scope="user.info.basic", created_at=now, updated_at=now), path)


def test_accounts_and_encrypted_rotation_are_isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("TIKTOK_TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode())
    path = str(tmp_path / "tokens.sqlite")
    _seed(path, "A", True); _seed(path, "B", False)
    old_ciphertext = sqlite3.connect(path).execute("SELECT refresh_token FROM tiktok_token WHERE open_id=?", ("A",)).fetchone()[0]
    fake = FakeRefresh()
    service.refresh_token_if_needed("A", path, client=fake)
    a = service.get_token("A", path); b = service.get_token("B", path)
    new_ciphertext = sqlite3.connect(path).execute("SELECT refresh_token FROM tiktok_token WHERE open_id=?", ("A",)).fetchone()[0]
    assert a.refresh_token == "rotated-r-A" and b.refresh_token == "r-B"
    assert old_ciphertext != new_ciphertext
    assert fake.calls == ["r-A"]
