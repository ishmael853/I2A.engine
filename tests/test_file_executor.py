import pytest

from i2a.development.approval import ProposalApproval
from i2a.development.file_executor import FileChangeExecutor
from i2a.development.proposal import (
    DevelopmentProposal,
    FileChange,
)
from pathlib import Path
from i2a.development import file_executor as executor_module
from i2a.development.workflow_execution_journal import (
    WorkflowExecutionJournal,
)


def create_approval(changes):
    proposal = DevelopmentProposal(
        project_name="Sample Project",
        summary="Apply approved project changes.",
        changes=changes,
    )

    approval = ProposalApproval(proposal)
    approval.approve()

    return approval

def create_journal(tmp_path, approval):
    operations = [
        {
            "operation": change.operation,
            "file_path": change.file_path,
        }
        for change in approval.proposal.changes
    ]

    return WorkflowExecutionJournal.create(
        tmp_path,
        approval.proposal.project_name,
        operations,
    )

def test_creates_file_in_workspace(tmp_path):
    executor = FileChangeExecutor()

    approval = create_approval([
        FileChange(
            operation="create",
            file_path="main.py",
            content="print('Hello')",
            reason="Create the entry point.",
        )
    ])

    result = executor.execute(approval, tmp_path)

    created_file = tmp_path / "main.py"

    assert created_file.exists()
    assert created_file.read_text(encoding="utf-8") == "print('Hello')"
    assert result["results"][0]["status"] == "success"


def test_modifies_existing_file(tmp_path):
    executor = FileChangeExecutor()

    existing_file = tmp_path / "main.py"
    existing_file.write_text("print('Old')", encoding="utf-8")

    approval = create_approval([
        FileChange(
            operation="modify",
            file_path="main.py",
            content="print('Updated')",
            reason="Update the application.",
        )
    ])

    executor.execute(approval, tmp_path)

    assert existing_file.read_text(encoding="utf-8") == "print('Updated')"


def test_rejects_pending_proposal(tmp_path):
    executor = FileChangeExecutor()

    proposal = DevelopmentProposal(
        project_name="Sample Project",
        summary="Pending changes.",
        changes=[
            FileChange(
                operation="create",
                file_path="main.py",
                content="print('Hello')",
                reason="Create the entry point.",
            )
        ],
    )

    approval = ProposalApproval(proposal)

    with pytest.raises(PermissionError):
        executor.execute(approval, tmp_path)


def test_rejects_path_outside_workspace(tmp_path):
    executor = FileChangeExecutor()

    approval = create_approval([
        FileChange(
            operation="create",
            file_path="../outside.py",
            content="print('Hello')",
            reason="Create an external file.",
        )
    ])

    with pytest.raises(ValueError):
        executor.execute(approval, tmp_path)


def test_rejects_existing_file_creation(tmp_path):
    executor = FileChangeExecutor()

    existing_file = tmp_path / "main.py"
    existing_file.write_text("Original", encoding="utf-8")

    approval = create_approval([
        FileChange(
            operation="create",
            file_path="main.py",
            content="Updated",
            reason="Create a file.",
        )
    ])

    with pytest.raises(FileExistsError):
        executor.execute(approval, tmp_path)

    assert existing_file.read_text(encoding="utf-8") == "Original"


def test_rejects_modification_of_missing_file(tmp_path):
    executor = FileChangeExecutor()

    approval = create_approval([
        FileChange(
            operation="modify",
            file_path="missing.py",
            content="print('Hello')",
            reason="Modify an existing file.",
        )
    ])

    with pytest.raises(FileNotFoundError):
        executor.execute(approval, tmp_path)


def test_rejects_missing_workspace(tmp_path):
    executor = FileChangeExecutor()

    approval = create_approval([
        FileChange(
            operation="create",
            file_path="main.py",
            content="print('Hello')",
            reason="Create the entry point.",
        )
    ])

    with pytest.raises(FileNotFoundError):
        executor.execute(approval, tmp_path / "missing")

def test_creates_backup_before_modifying_file(tmp_path):
    executor = FileChangeExecutor()

    existing_file = tmp_path / "main.py"
    existing_file.write_text(
        "print('original')",
        encoding="utf-8",
    )

    approval = create_approval([
        FileChange(
            operation="modify",
            file_path="main.py",
            content="print('updated')",
            reason="Update the application.",
        )
    ])

    executor.execute(approval, tmp_path)

    backup_file = tmp_path / "main.py.i2a-backup"

    assert backup_file.exists()
    assert backup_file.read_text(encoding="utf-8") == "print('original')"
    assert existing_file.read_text(encoding="utf-8") == "print('updated')"

def test_rejects_existing_backup(tmp_path):
    executor = FileChangeExecutor()

    existing_file = tmp_path / "main.py"
    existing_file.write_text("Original", encoding="utf-8")

    backup_file = tmp_path / "main.py.i2a-backup"
    backup_file.write_text("Existing backup", encoding="utf-8")

    approval = create_approval([
        FileChange(
            operation="modify",
            file_path="main.py",
            content="Updated",
            reason="Update the application.",
        )
    ])

    with pytest.raises(FileExistsError):
        executor.execute(approval, tmp_path)

    assert existing_file.read_text(encoding="utf-8") == "Original"
    assert backup_file.read_text(encoding="utf-8") == "Existing backup"

def test_preserves_original_file_if_atomic_replace_failes(
        tmp_path, monkeypatch
):

    import i2a.development.file_executor as executor_module

    executor = FileChangeExecutor()

    existing_file = tmp_path / "main.py"
    existing_file.write_text("original", encoding="utf-8")

    approval = create_approval([
        FileChange(
            operation="modify",
            file_path="main.py",
            content="updated",
            reason="Update the application.",
        )
    ])

    def failing_replace(source, destination):
        raise OSError("simulated replacement failure")

    monkeypatch.setattr(
        executor_module.os,
        "replace",
        failing_replace,
    )

    result = executor.execute(approval, tmp_path)

    assert result["results"][0]["status"] == "failed"
    assert existing_file.read_text(encoding="utf-8") == "original"
    assert (tmp_path / "main.py.i2a-backup").exists()
    assert not list(tmp_path.glob("*.i2a-tmp"))

def test_restores_file_from_backup(tmp_path):
    executor = FileChangeExecutor()

    existing_file = tmp_path / "main.py"
    existing_file.write_text("Original", encoding="utf-8")

    backup_file = executor._create_backup(existing_file)

    existing_file.write_text("Updated", encoding="utf-8")

    executor._restore_backup(existing_file, backup_file)

    assert existing_file.read_text(encoding="utf-8") == "Original"
    assert backup_file.exists()

def test_removes_partial_backup_when_copy_fails(
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch
) -> None:
    executor = FileChangeExecutor()

    existing_file = tmp_path / "main.py"
    existing_file.write_text("original", encoding="utf-8")

    backup_file = tmp_path / "main.py.i2a-backup"

    def failing_copy(source, destination):
        Path(destination).write_text(
            "partial backup",
            encoding="utf-8",
        )
        raise OSError("Simulated backup copy failure.")

    monkeypatch.setattr(
        executor_module.shutil,
        "copy2",
        failing_copy,
    )

    with pytest.raises(
        OSError,
        match="Simulated backup copy failure",
    ):
        executor._create_backup(existing_file)

    assert not backup_file.exists()
    marker_file = tmp_path / "main.py.i2a-backup.transaction.json"
    assert not marker_file.exists()

def test_rejects_corrupted_backup(tmp_path):
    executor = FileChangeExecutor()

    existing_file = tmp_path / "main.py"
    existing_file.write_text("Original", encoding="utf-8")

    backup_file = executor._create_backup(existing_file)

    existing_file.write_text("Updated", encoding="utf-8")

    backup_file.write_text(
        "Corrupted backup",
        encoding="utf-8",
    )

    with pytest.raises(OSError, match="integrity verification failed"):
        executor._restore_backup(existing_file, backup_file)

    assert existing_file.read_text(encoding="utf-8") == "Updated"

def test_rejects_invalid_backup_checksum(tmp_path):
    executor = FileChangeExecutor()

    existing_file = tmp_path / "main.py"
    existing_file.write_text("Original", encoding="utf-8")

    backup_file = executor._create_backup(existing_file)
    checksum_file = executor._checksum_path(backup_file)

    checksum_file.write_text(
        "not-a-valid-checksum",
        encoding="utf-8",
    )

    with pytest.raises(OSError, match="Invalid backup checksum"):
        executor._restore_backup(existing_file, backup_file)

    assert existing_file.read_text(encoding="utf-8") == "Original"


def test_rejects_empty_backup_checksum(tmp_path):
    executor = FileChangeExecutor()

    existing_file = tmp_path / "main.py"
    existing_file.write_text("Original", encoding="utf-8")

    backup_file = executor._create_backup(existing_file)
    checksum_file = executor._checksum_path(backup_file)

    checksum_file.write_text(
        "",
        encoding="utf-8",
    )

    with pytest.raises(OSError, match="Invalid backup checksum"):
        executor._restore_backup(existing_file, backup_file)

    assert existing_file.read_text(encoding="utf-8") == "Original"


def test_rollback_previous_changes_when_later_change_falls(
        tmp_path, monkeypatch
):
    executor = FileChangeExecutor()

    existing_file = tmp_path / "main.py"
    existing_file.write_text("Original", encoding="utf-8")

    approval = create_approval([
        FileChange(
            operation="create",
            file_path="new.py",
            content="print('new')",
            reason="Create another file.",
        ),
        FileChange(
            operation="modify",
            file_path="main.py",
            content="Updated",
            reason="Update the application.",
        ),
    ])

    original_atomic_write = executor._atomic_write

    def failing_atomic_write(target, content):
        raise OSError("Simulated failure")

    monkeypatch.setattr(
        executor,
        "_atomic_write",
        failing_atomic_write,
    )

    result = executor.execute(approval, tmp_path)

    assert existing_file.read_text(encoding="utf-8") == "Original"
    assert not (tmp_path / "new.py").exists()

    assert result["results"][0]["status"] == "rolled_back"
    assert result["results"][1]["status"] == "failed"


def test_removes_partially_created_file_when_write_failes(
        tmp_path, monkeypatch
):
    from pathlib import Path

    executor = FileChangeExecutor()

    approval = create_approval([
        FileChange(
            operation="create",
            file_path="main.py",
            content="print('Hello Kenya')",
            reason="Create the entry point.",
        )
    ])

    created_file = tmp_path / "main.py"
    original_open = Path.open

    class FailingWriter:
        def __init__(self, file):
            self.file = file

        def __enter__(self):
            self.file.__enter__()
            return self

        def __exit__(self, *args):
            return self.file.__exit__(*args)

        def write(self, content):
            self.file.write(content[:5])
            raise OSError("Simulated partial write failure.")

    def failing_open(path, mode="r", *args, **kwargs):
        file = original_open(path, mode, *args, **kwargs)

        if path == created_file and mode == "x":
            return FailingWriter(file)

        return file
    
    monkeypatch.setattr(Path, "open", failing_open)

    result = executor.execute(approval, tmp_path)

    assert result["results"][0]["status"] == "failed"
    assert not created_file.exists()

def test_reports_rollback_failure(
        tmp_path, monkeypatch
):
    executor = FileChangeExecutor()

    approval = create_approval([
        FileChange(
            operation="create",
            file_path="new.py",
            content="print('new')",
            reason="Create a file.",
        ),
        FileChange(
            operation="create",
            file_path="second.py",
            content="print('second')",
            reason="Create another file",
        ),
    ])

    original_unlink = Path.unlink

    def failing_unlink(path, *args, **kwargs):
        if path == tmp_path / "new.py":
            raise OSError("Simulated rollback failure.")

        return original_unlink(path, *args, **kwargs)

    original_open = Path.open

    def failing_open(path, mode="r", *args, **kwargs):
        if path == tmp_path / "second.py" and mode == "x":
            raise OSError("Simulated creation failure.")

        return original_open(path, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", failing_unlink)
    monkeypatch.setattr(Path, "open", failing_open)

    result = executor.execute(approval, tmp_path)

    assert result["results"][0]["status"] == "rollback_failed"
    assert result["results"][1]["status"] == "failed"
    assert (tmp_path / "new.py").exists()


def test_reports_missing_backup_during_rollback(tmp_path):
    executor = FileChangeExecutor()

    target = tmp_path / "main.py"
    target.write_text("Updated", encoding="utf-8")

    missing_backup = tmp_path / ".i2a-backup" / "main.py"

    errors = executor._rollback_operations([
        (
            FileChange(
                operation="modify",
                file_path="main.py",
                content="Original",
                reason="Restore original content.",
            ),
            target,
            missing_backup,
        )
    ])

    assert len(errors) == 1
    assert errors[0]["file_path"] == "main.py"
    assert "Backup file is missing" in errors[0]["error"]
    assert target.read_text(encoding="utf-8") == "Updated"

def test_removes_backup_when_checksum_write_fails(
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch
) -> None:
    executor = FileChangeExecutor()

    existing_file = tmp_path / "main.py"
    existing_file.write_text("Iriginal", encoding="utf-8")

    backup_file = tmp_path / "main.py.i2a-backup"

    def failing_write_text(self, *args, **kwargs):
        raise OSError("Simulated checksum write failure.")

    monkeypatch.setattr(
        Path,
        "write_text",
        failing_write_text,
    )

    with pytest.raises(
        OSError,
        match="Simulated checksum write failure",
    ):
        executor._create_backup(existing_file)

def test_removes_backup_and_checksum_when_metadata_write_fails(
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch
) -> None:
    executor = FileChangeExecutor()

    existing_file = tmp_path / "main.py"
    existing_file.write_text("Original", encoding="utf-8")

    backup_file = tmp_path / "main.py.i2a-backup"
    checksum_file = backup_file.with_name(
        f"{backup_file.name}.sha256"
    )

    original_write_text = Path.write_text

    def failing_metadata_write(self, data, *args, **kwargs):
        if self.name.endswith(".metadata.json"):
            raise OSError("Simulated metadata write failure.")

        return original_write_text(self, data, *args, **kwargs)

    monkeypatch.setattr(
        Path,
        "write_text",
        failing_metadata_write,
    )

    with pytest.raises(
        OSError,
        match="Simulated metadata write failure",
    ):
        executor._create_backup(existing_file)

    assert not backup_file.exists()
    assert not checksum_file.exists()

def test_removes_transaction_marker_after_successful_backup(
        tmp_path: Path,
) -> None:
    executor = FileChangeExecutor()

    existing_file = tmp_path / "main.py"
    existing_file.write_text("Original", encoding="utf-8")

    executor._create_backup(existing_file)

    marker_file = tmp_path / "main.py.i2a-backup.transaction.json"

    assert not marker_file.exists()


def test_records_successful_create_in_journal(tmp_path):
    executor = FileChangeExecutor()

    approval = create_approval(
        [
            FileChange(
                operation="create",
                file_path="main.py",
                content="print('Hello')",
                reason="Create the entry point.",
            )
        ]
    )

    journal = create_journal(tmp_path, approval)

    executor.execute(approval, tmp_path, journal=journal)

    loaded = WorkflowExecutionJournal.load(journal.journal_path)
    operation = loaded.data["operations"][0]

    assert operation["status"] == "success"
    assert operation["before_checksum"] is None
    assert operation["expected_checksum"] is not None


def test_records_successful_modify_in_journal(tmp_path):
    executor = FileChangeExecutor()

    target = tmp_path / "main.py"
    target.write_text("Original", encoding="utf-8")

    approval = create_approval(
        [
            FileChange(
                operation="modify",
                file_path="main.py",
                content="Updated",
                reason="Update the application.",
            )
        ]
    )

    journal = create_journal(tmp_path, approval)

    executor.execute(approval, tmp_path, journal=journal)

    loaded = WorkflowExecutionJournal.load(journal.journal_path)
    operation = loaded.data["operations"][0]

    assert operation["status"] == "success"
    assert operation["before_checksum"] is not None
    assert operation["expected_checksum"] is not None
    assert operation["backup_path"] == str(tmp_path / "main.py.i2a-backup")


def test_records_failed_operation_in_journal(tmp_path, monkeypatch):
    executor = FileChangeExecutor()

    target = tmp_path / "main.py"
    target.write_text("Original", encoding="utf-8")

    approval = create_approval(
        [
            FileChange(
                operation="modify",
                file_path="main.py",
                content="Updated",
                reason="Update the application.",
            )
        ]
    )

    journal = create_journal(tmp_path, approval)

    def failing_atomic_write(target, content):
        raise OSError("Simulated write failure.")

    monkeypatch.setattr(
        executor,
        "_atomic_write",
        failing_atomic_write,
    )

    executor.execute(approval, tmp_path, journal=journal)

    loaded = WorkflowExecutionJournal.load(journal.journal_path)

    assert loaded.data["operations"][0]["status"] == "failed"
    assert target.read_text(encoding="utf-8") == "Original"


def test_records_successful_rollback_in_journal(
    tmp_path,
    monkeypatch,
):
    executor = FileChangeExecutor()

    approval = create_approval(
        [
            FileChange(
                operation="create",
                file_path="first.py",
                content="First",
                reason="Create first file.",
            ),
            FileChange(
                operation="create",
                file_path="second.py",
                content="Second",
                reason="Create second file.",
            ),
        ]
    )

    journal = create_journal(tmp_path, approval)

    original_open = Path.open

    def failing_open(path, mode="r", *args, **kwargs):
        if path == tmp_path / "second.py" and mode == "x":
            raise OSError("Simulated creation failure.")

        return original_open(path, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", failing_open)

    executor.execute(approval, tmp_path, journal=journal)

    loaded = WorkflowExecutionJournal.load(journal.journal_path)

    assert loaded.data["operations"][0]["status"] == "rolled_back"
    assert loaded.data["operations"][1]["status"] == "failed"
