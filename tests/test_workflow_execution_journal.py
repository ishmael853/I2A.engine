import json

import pytest

from i2a.development.workflow_execution_journal import (
    WorkflowExecutionJournal,
)


@pytest.fixture
def workspace(tmp_path):
    return tmp_path


@pytest.fixture
def operations():
    return [
        {
            "operation": "create",
            "file_path": "src/main.py",
        },
        {
            "operation": "modify",
            "file_path": "src/config.py",
        },
    ]


def test_creates_journal(workspace, operations):
    journal = WorkflowExecutionJournal.create(
        workspace,
        "Demo Project",
        operations,
    )

    assert journal.journal_path.exists()
    assert journal.data["project_name"] == "Demo Project"
    assert journal.data["status"] == "pending"
    assert len(journal.data["operations"]) == 2


def test_creates_unique_journals(workspace, operations):
    first = WorkflowExecutionJournal.create(
        workspace,
        "Demo Project",
        operations,
    )

    second = WorkflowExecutionJournal.create(
        workspace,
        "Demo Project",
        operations,
    )

    assert first.journal_path != second.journal_path


def test_records_operation_details(workspace, operations):
    journal = WorkflowExecutionJournal.create(
        workspace,
        "Demo Project",
        operations,
    )

    first = journal.data["operations"][0]

    assert first["index"] == 0
    assert first["operation"] == "create"
    assert first["file_path"] == "src/main.py"
    assert first["status"] == "pending"


def test_updates_workflow_status(workspace, operations):
    journal = WorkflowExecutionJournal.create(
        workspace,
        "Demo Project",
        operations,
    )

    journal.set_workflow_status("in_progress")

    loaded = WorkflowExecutionJournal.load(journal.journal_path)

    assert loaded.data["status"] == "in_progress"


def test_rejects_invalid_workflow_status(workspace, operations):
    journal = WorkflowExecutionJournal.create(
        workspace,
        "Demo Project",
        operations,
    )

    with pytest.raises(ValueError):
        journal.set_workflow_status("unknown")


def test_updates_operation_status(workspace, operations):
    journal = WorkflowExecutionJournal.create(
        workspace,
        "Demo Project",
        operations,
    )

    journal.set_operation_status(
        0,
        "in_progress",
        before_checksum="before-hash",
        expected_checksum="expected-hash",
    )

    loaded = WorkflowExecutionJournal.load(journal.journal_path)
    operation = loaded.data["operations"][0]

    assert operation["status"] == "in_progress"
    assert operation["before_checksum"] == "before-hash"
    assert operation["expected_checksum"] == "expected-hash"


def test_records_backup_path(workspace, operations):
    journal = WorkflowExecutionJournal.create(
        workspace,
        "Demo Project",
        operations,
    )

    journal.set_operation_status(
        1,
        "success",
        backup_path=str(workspace / "config.py.i2a-backup"),
    )

    loaded = WorkflowExecutionJournal.load(journal.journal_path)

    assert loaded.data["operations"][1]["backup_path"] == str(
        workspace / "config.py.i2a-backup"
    )


def test_rejects_invalid_operation_status(workspace, operations):
    journal = WorkflowExecutionJournal.create(
        workspace,
        "Demo Project",
        operations,
    )

    with pytest.raises(ValueError):
        journal.set_operation_status(0, "unknown")


def test_rejects_invalid_operation_index(workspace, operations):
    journal = WorkflowExecutionJournal.create(
        workspace,
        "Demo Project",
        operations,
    )

    with pytest.raises(IndexError):
        journal.set_operation_status(10, "success")


def test_rejects_boolean_operation_index(workspace, operations):
    journal = WorkflowExecutionJournal.create(
        workspace,
        "Demo Project",
        operations,
    )

    with pytest.raises(IndexError):
        journal.set_operation_status(True, "success")


def test_rejects_empty_project_name(workspace):
    with pytest.raises(ValueError):
        WorkflowExecutionJournal.create(
            workspace,
            " ",
            [],
        )


def test_rejects_invalid_operation_type(workspace):
    with pytest.raises(ValueError):
        WorkflowExecutionJournal.create(
            workspace,
            "Demo Project",
            [
                {
                    "operation": "delete",
                    "file_path": "src/main.py",
                }
            ],
        )


def test_rejects_invalid_operation_path(workspace):
    with pytest.raises(ValueError):
        WorkflowExecutionJournal.create(
            workspace,
            "Demo Project",
            [
                {
                    "operation": "create",
                    "file_path": "",
                }
            ],
        )


def test_rejects_non_dictionary_operation(workspace):
    with pytest.raises(TypeError):
        WorkflowExecutionJournal.create(
            workspace,
            "Demo Project",
            ["invalid"],
        )


def test_rejects_missing_workspace(tmp_path):
    missing_workspace = tmp_path / "missing"

    with pytest.raises(FileNotFoundError):
        WorkflowExecutionJournal.create(
            missing_workspace,
            "Demo Project",
            [],
        )


def test_rejects_invalid_journal_schema(workspace, operations):
    journal = WorkflowExecutionJournal.create(
        workspace,
        "Demo Project",
        operations,
    )

    data = json.loads(journal.journal_path.read_text(encoding="utf-8"))
    data["schema_version"] = 999

    journal.journal_path.write_text(
        json.dumps(data),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="version"):
        WorkflowExecutionJournal.load(journal.journal_path)


def test_rejects_missing_journal_fields(workspace, operations):
    journal = WorkflowExecutionJournal.create(
        workspace,
        "Demo Project",
        operations,
    )

    data = json.loads(journal.journal_path.read_text(encoding="utf-8"))
    del data["execution_id"]

    journal.journal_path.write_text(
        json.dumps(data),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="missing required fields"):
        WorkflowExecutionJournal.load(journal.journal_path)


def test_rejects_journal_outside_expected_directory(tmp_path, operations):
    workspace = tmp_path / "workspace"
    workspace.mkdir()

    journal = WorkflowExecutionJournal.create(
        workspace,
        "Demo Project",
        operations,
    )

    moved_journal = tmp_path / "moved.json"
    moved_journal.write_text(
        journal.journal_path.read_text(encoding="utf-8"),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="outside"):
        WorkflowExecutionJournal.load(moved_journal)


def test_persists_operation_updates_after_reload(workspace, operations):
    journal = WorkflowExecutionJournal.create(
        workspace,
        "Demo Project",
        operations,
    )

    journal.set_operation_status(0, "success")
    journal.set_operation_status(1, "in_progress")
    journal.set_workflow_status("in_progress")

    loaded = WorkflowExecutionJournal.load(journal.journal_path)

    assert loaded.data["status"] == "in_progress"
    assert loaded.data["operations"][0]["status"] == "success"
    assert loaded.data["operations"][1]["status"] == "in_progress"
