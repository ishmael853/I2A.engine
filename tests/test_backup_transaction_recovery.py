import json
import hashlib
import pytest

from pathlib import Path

from i2a.development.backup_transaction import BackupTransaction
from i2a.development.backup_transaction_recovery import (
    BackupTransactionRecovery,
)

def test_finds_incomplete_transactions_in_workspace(
        tmp_path: Path,
) -> None:
    nested = tmp_path / "project" / "src"
    nested.mkdir(parents=True)

    root_transaction = BackupTransaction.create(
        tmp_path / "main.py"
    )
    nested_transaction = BackupTransaction.create(
        nested / "app.py"
    )

    root_transaction.begin()
    nested_transaction.begin()

    recovery = BackupTransactionRecovery(tmp_path)

    found = recovery.find_incomplete_transactions()

    assert root_transaction.marker in found
    assert nested_transaction.marker in found
    assert len(found) == 2

def test_returns_empty_list_when_no_transaction_exist(
        tmp_path: Path,
) -> None:
    recovery = BackupTransactionRecovery(tmp_path)

    assert recovery.find_incomplete_transactions() == []


def test_validates_transaction_marker_paths(
    tmp_path: Path,
) -> None:
    target = tmp_path / "main.py"
    transaction = BackupTransaction.create(target)
    transaction.begin()

    recovery = BackupTransactionRecovery(tmp_path)

    data = recovery.validate_transaction_marker(transaction.marker)

    assert data["status"] == "in_progress"
    assert data["target"] == str(target)


def test_rejects_inconsistent_transaction_paths(
    tmp_path: Path,
) -> None:
    target = tmp_path / "main.py"
    transaction = BackupTransaction.create(target)
    transaction.begin()

    data = BackupTransaction.load_marker(transaction.marker)
    data["backup"] = str(tmp_path.parent / "outside.i2a-backup")

    transaction.marker.write_text(
        json.dumps(data),
        encoding="utf-8",
    )

    recovery = BackupTransactionRecovery(tmp_path)

    with pytest.raises(
        ValueError,
        match="inconsistent file paths",
    ):
        recovery.validate_transaction_marker(transaction.marker)


def test_rejects_symbolic_link_transaction_marker(
    tmp_path: Path,
) -> None:
    target = tmp_path / "main.py"
    transaction = BackupTransaction.create(target)
    transaction.begin()

    link = tmp_path / "linked.i2a-backup.transaction.json"

    try:
        link.symlink_to(transaction.marker)
    except (OSError, NotImplementedError):
        pytest.skip("Symbolic links are unavailable.")

    recovery = BackupTransactionRecovery(tmp_path)

    with pytest.raises(
        ValueError,
        match="Symbolic link transaction markers",
    ):
        recovery.validate_transaction_marker(link)

def test_inspects_incomplete_transaction(
        tmp_path: Path,
) -> None:
    target = tmp_path / "main.py"
    target.write_text("print{'hello'}", encoding="utf-8")

    transaction = BackupTransaction.create(target)
    transaction.begin()

    recovery = BackupTransactionRecovery(tmp_path)

    result = recovery.inspect_transaction(transaction.marker)

    assert result["status"] == "incomplete"
    assert str(transaction.backup) in result["missing"]
    assert str(transaction.checksum) in result["missing"]
    assert str(transaction.metadata) in result["missing"]

def test_inspects_complete_transaction(
        tmp_path: Path,
) -> None:
    target = tmp_path / "main.py"
    target.write_text("print('hello')", encoding="utf-8")

    transaction = BackupTransaction.create(target)
    transaction.begin()

    transaction.backup.write_text(
        target.read_text(encoding="utf-8"),
        encoding="utf-8",
    )

    checksum = hashlib.sha256(
        transaction.backup.read_bytes()
    ).hexdigest()

    transaction.checksum.write_text(
        checksum,
        encoding="utf-8",
    )

    transaction.metadata.write_text(
        json.dumps({
            "created_at": "2026-11-29T00:00:00+00:00",
        }),
        encoding="utf-8",
    )

    recovery = BackupTransactionRecovery(tmp_path)

    result = recovery.inspect_transaction(transaction.marker)

    assert result["status"] == "complete"
    assert result["backup"] == str(transaction.backup)
    assert result["checksum"] == str(transaction.checksum)
    assert result["metadata"] == str(transaction.metadata)

def test_inspects_invalid_transaction(
        tmp_path: Path,
) -> None:
    target = tmp_path / "main.py"
    target.write_text("print('hello')", encoding="utf-8")

    transaction = BackupTransaction.create(target)
    transaction.begin()

    transaction.backup.write_text(
        target.read_text(encoding="utf-8"),
        encoding="utf-8",
    )

    transaction.checksum.write_text(
        "0" * 64,
        encoding="utf-8",
    )

    transaction.metadata.write_text(
        json.dumps({
            "created_at": "2026-11-29T00:00:00+00:00",
        }),
        encoding="utf-8",
    )

    recovery = BackupTransactionRecovery(tmp_path)

    result = recovery.inspect_transaction(transaction.marker)

    assert result["status"] == "invalid"
    assert "integrity" in result["error"].lower()

def test_recovers_incomplete_transaction(
        tmp_path: Path,
) -> None:
    target = tmp_path / "main.py"
    target.write_text("print('hello')", encoding="utf-8")

    transaction = BackupTransaction.create(target)
    transaction.begin()

    transaction.backup.write_text(
        "temporary backup",
        encoding="utf-8"
    )

    recovery = BackupTransactionRecovery(tmp_path)

    result = recovery.recover_transaction(transaction.marker)

    assert result["status"] == "recovered"
    assert result["action"] == "removed_incomplete_transaction"
    assert target.exists()
    assert not transaction.backup.exists()
    assert not transaction.checksum.exists()
    assert not transaction.metadata.exists()
    assert not transaction.marker.exists()

def test_recovers_complete_transaction(
        tmp_path: Path,
) -> None:
    target = tmp_path / "main.py"
    target.write_text("print('helloe')", encoding="utf-8")

    transaction = BackupTransaction.create(target)
    transaction.begin()

    transaction.backup.write_text(
        target.read_text(encoding="utf-8"),
        encoding="utf-8",
    )

    checksum = hashlib.sha256(
        transaction.backup.read_bytes()
    ).hexdigest()

    transaction.checksum.write_text(
        checksum,
        encoding="utf-8",
    )

    transaction.metadata.write_text(
        json.dumps(
            {
                "created_at": "2026-11-29T00:00:00+00:00",
            }
        ),
        encoding="utf-8",
    )

    recovery = BackupTransactionRecovery(tmp_path)

    result = recovery.recover_transaction(transaction.marker)

    assert result["status"] == "recovered"
    assert result["action"] == "removed_completed_transaction_marker"
    assert target.exists()
    assert transaction.backup.exists()
    assert transaction.checksum.exists()
    assert transaction.metadata.exists()
    assert not transaction.marker.exists()

def test_does_not_recover_invalid_transaction(
        tmp_path: Path,
) -> None:
    target = tmp_path / "main.py"
    target.write_text("print('hello')", encoding="utf-8")

    transaction = BackupTransaction.create(target)
    transaction.begin()

    transaction.backup.write_text(
        target.read_text(encoding="utf-8"),
        encoding="utf-8",
    )

    transaction.checksum.write_text(
        "0" * 64,
        encoding="utf-8",
    )

    transaction.metadata.write_text(
        json.dumps(
            {
                "created_at": "2026-11-29T00:00:00+00:00",
            }
        ),
        encoding="utf-8",
    )

    recovery = BackupTransactionRecovery(tmp_path)

    result = recovery.recover_transaction(transaction.marker)

    assert result["status"] == "invalid"
    assert transaction.marker.exists()
    assert transaction.backup.exists()
    assert transaction.checksum.exists()
    assert transaction.metadata.exists()