from pathlib import Path

import pytest

from i2a.development.workflow_execution_journal import (
    WorkflowExecutionJournal,
)
from i2a.development.workflow_recovery import (
    DevelopmentWorkflowRecovery,
)


def create_workspace(tmp_path: Path) -> Path:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    return workspace


def test_find_incomplete_workflows_returns_in_progress_journal(tmp_path):
    workspace = create_workspace(tmp_path)

    journal = WorkflowExecutionJournal.create(
        workspace,
        "Demo Project",
        [
            {
                "operation": "create",
                "file_path": "app.py",
            }
        ],
    )

    journal.set_workflow_status("in_progress")

    recovery = DevelopmentWorkflowRecovery(workspace)

    result = recovery.find_incomplete_workflows()

    assert result == [journal.journal_path]


def test_find_incomplete_workflows_ignores_completed_journal(tmp_path):
    workspace = create_workspace(tmp_path)

    journal = WorkflowExecutionJournal.create(
        workspace,
        "Demo Project",
        [
            {
                "operation": "create",
                "file_path": "app.py",
            }
        ],
    )

    journal.set_workflow_status("completed")

    recovery = DevelopmentWorkflowRecovery(workspace)

    result = recovery.find_incomplete_workflows()

    assert result == []


def test_find_incomplete_workflows_returns_interrupted_journal(tmp_path):
    workspace = create_workspace(tmp_path)

    journal = WorkflowExecutionJournal.create(
        workspace,
        "Demo Project",
        [
            {
                "operation": "modify",
                "file_path": "app.py",
            }
        ],
    )

    journal.set_workflow_status("interrupted")

    recovery = DevelopmentWorkflowRecovery(workspace)

    result = recovery.find_incomplete_workflows()

    assert result == [journal.journal_path]


def test_find_incomplete_workflows_returns_empty_when_directory_missing(
    tmp_path,
):
    workspace = create_workspace(tmp_path)

    recovery = DevelopmentWorkflowRecovery(workspace)

    assert recovery.find_incomplete_workflows() == []


def test_inspect_workflow_reports_operation_requiring_attention(
    tmp_path,
):
    workspace = create_workspace(tmp_path)

    journal = WorkflowExecutionJournal.create(
        workspace,
        "Demo Project",
        [
            {
                "operation": "create",
                "file_path": "app.py",
            },
            {
                "operation": "modify",
                "file_path": "config.py",
            },
        ],
    )

    journal.set_workflow_status("in_progress")
    journal.set_operation_status(0, "success")
    journal.set_operation_status(1, "in_progress")

    recovery = DevelopmentWorkflowRecovery(workspace)

    result = recovery.inspect_workflow(journal.journal_path)

    assert result["execution_id"] == journal.data["execution_id"]
    assert result["project_name"] == "Demo Project"
    assert result["status"] == "in_progress"
    assert len(result["operations_requiring_attention"]) == 1
    assert result["operations_requiring_attention"][0]["file_path"] == "config.py"
    assert result["requires_recovery"] is True


def test_inspect_completed_workflow_does_not_require_recovery(
    tmp_path,
):
    workspace = create_workspace(tmp_path)

    journal = WorkflowExecutionJournal.create(
        workspace,
        "Demo Project",
        [
            {
                "operation": "create",
                "file_path": "app.py",
            }
        ],
    )

    journal.set_operation_status(0, "success")
    journal.set_workflow_status("completed")

    recovery = DevelopmentWorkflowRecovery(workspace)

    result = recovery.inspect_workflow(journal.journal_path)

    assert result["status"] == "completed"
    assert result["operations_requiring_attention"] == []
    assert result["requires_recovery"] is False


def test_inspect_workflow_detects_uncertain_operation(
    tmp_path,
):
    workspace = create_workspace(tmp_path)

    journal = WorkflowExecutionJournal.create(
        workspace,
        "Demo Project",
        [
            {
                "operation": "modify",
                "file_path": "app.py",
            }
        ],
    )

    journal.set_operation_status(0, "uncertain")

    recovery = DevelopmentWorkflowRecovery(workspace)

    result = recovery.inspect_workflow(journal.journal_path)

    assert len(result["operations_requiring_attention"]) == 1
    assert result["operations_requiring_attention"][0]["status"] == "uncertain"
    assert result["requires_recovery"] is True


def test_inspect_workflow_rejects_journal_outside_workspace(tmp_path):
    workspace = create_workspace(tmp_path)
    outside_journal = tmp_path / "outside.json"

    outside_journal.write_text("{}", encoding="utf-8")

    recovery = DevelopmentWorkflowRecovery(workspace)

    with pytest.raises(ValueError, match="escapes the selected workspace"):
        recovery.inspect_workflow(outside_journal)


def test_recovery_does_not_modify_journal(tmp_path):
    workspace = create_workspace(tmp_path)

    journal = WorkflowExecutionJournal.create(
        workspace,
        "Demo Project",
        [
            {
                "operation": "create",
                "file_path": "app.py",
            }
        ],
    )

    journal.set_workflow_status("in_progress")
    journal.set_operation_status(0, "in_progress")

    before = journal.journal_path.read_text(encoding="utf-8")

    recovery = DevelopmentWorkflowRecovery(workspace)

    result = recovery.inspect_workflow(journal.journal_path)

    after = journal.journal_path.read_text(encoding="utf-8")

    assert result["requires_recovery"] is True
    assert after == before


def test_find_incomplete_workflows_reports_corrupted_journal(
    tmp_path,
):
    workspace = create_workspace(tmp_path)

    valid_journal = WorkflowExecutionJournal.create(
        workspace,
        "Valid Project",
        [
            {
                "operation": "create",
                "file_path": "app.py",
            }
        ],
    )

    valid_journal.set_workflow_status("in_progress")

    journal_directory = workspace / ".i2a-workflows"
    corrupted_journal = journal_directory / "corrupted.json"

    corrupted_journal.write_text(
        "{ invalid json content",
        encoding="utf-8",
    )

    recovery = DevelopmentWorkflowRecovery(workspace)

    result = recovery.find_incomplete_workflows()

    assert result == [valid_journal.journal_path]

    assert len(recovery.invalid_journals) == 1

    assert recovery.invalid_journals[0]["status"] == "invalid"

    assert recovery.invalid_journals[0]["journal"] == str(corrupted_journal)

    assert recovery.invalid_journals[0]["error"]
