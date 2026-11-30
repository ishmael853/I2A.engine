from pathlib import Path

from i2a.development.backup_transaction import BackupTransaction

def test_creates_transaction_paths(tmp_path: Path) -> None:
    target = tmp_path / "main.py"

    transaction = BackupTransaction.create(target)

    assert transaction.target == target
    assert transaction.backup == tmp_path / "main.py.i2a-backup"
    assert transaction.checksum == tmp_path / "main.py.i2a-backup.sha256"
    assert transaction.metadata == tmp_path / "main.py.i2a-backup.metadata.json"
    assert transaction.marker == tmp_path / "main.py.i2a-backup.transaction.json"

def test_begin_creates_transaction_marker(tmp_path: Path) -> None:
    target = tmp_path / "main.py"
    transaction = BackupTransaction.create(target)

    transaction.begin()

    assert transaction.marker.exists()

def test_complete_removes_transaction_marker(tmp_path: Path) -> None:
    target = tmp_path / "main.py"
    transaction = BackupTransaction.create(target)

    transaction.begin()
    transaction.complete()

    assert not transaction.marker.exists()

def test_begin_records_in_progress_status(tmp_path: Path) -> None:
    target = tmp_path / "main.py"
    transaction = BackupTransaction.create(target)

    transaction.begin()

    market_data = transaction.marker.read_text(encoding="utf-8")

    import json
    data = json.loads(market_data)

    assert data["status"] == "in_progress"
    assert data["target"] == str(target)
    assert data["backup"] == str(transaction.backup)

def test_finds_incomplete_transactions(tmp_path: Path) -> None:
    target = tmp_path / "main.py"
    transaction = BackupTransaction.create(target)

    transaction.begin()

    found = BackupTransaction.find_incomplete(tmp_path)

    assert transaction.marker in found

def test_load_marker_returns_transaction_data(tmp_path: Path) -> None:
    target = tmp_path / "main.py"
    transaction = BackupTransaction.create(target)

    transaction.begin()

    data = BackupTransaction.load_marker(transaction.marker)

    assert data["status"] == "in_progress"
    assert data["target"] == str(target)
    assert data["backup"] == str(transaction.backup)

def test_rejects_marker_missing_required_fields(
        tmp_path: Path,
) -> None:
    marker = tmp_path / "onvalid.transaction.json"

    marker.write_text(
        '{"status": "in_progress"}',
        encoding="utf-8",
    )

    import pytest

    with pytest.raises(
        ValueError,
        match="missing required fields",
    ):
        BackupTransaction.load_marker(marker)


def test_rejects_marker_with_invalid_status(
    tmp_path: Path,
) -> None:
    import json
    import pytest

    marker = tmp_path / "invalid.transaction.json"

    marker.write_text(
        json.dumps(
            {
                "target": "main.py",
                "backup": "main.py.i2a-backup",
                "checksum": "main.py.i2a-backup.sha256",
                "metadata": "main.py.i2a-backup.metadata.json",
                "status": "completed",
                "created_at": "2026-11-29T00:00:00+00:00",
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(
        ValueError,
        match="invalid status",
    ):
        BackupTransaction.load_marker(marker)
