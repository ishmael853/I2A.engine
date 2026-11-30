from pathlib import Path
import json
import hashlib
from datetime import datetime, timedelta, timezone

import pytest

from i2a.development.approval import ProposalApproval
from i2a.development.backup_cleanup import BackupCleanupApproval
from i2a.development.retention_approval import BackupRetentionApproval
from i2a.development.retention_policy import BackupRetentionPolicy
from i2a.development.proposal import DevelopmentProposal, FileChange
from i2a.development.workflow import DevelopmentWorkflow
from i2a.development.workflow_execution_journal import (
    WorkflowExecutionJournal,
)

class FakePlanner:
    def __init__(self, plan: dict) -> None:
        self.plan = plan
        self.last_instruction = None
        self.last_workspace = None

    def create_plan(self, instruction, workspace_path=None):
        self.last_instruction = instruction
        self.last_workspace = workspace_path
        return self.plan


class FakeProposalGenerator:
    def __init__(self, proposal: DevelopmentProposal) -> None:
        self.proposal = proposal
        self.received_plan = None

    def generate(self, development_plan):
        self.received_plan = development_plan
        return self.proposal


class FakePreviewer:
    def __init__(self) -> None:
        self.received_proposal = None
        self.received_workspace = None

    def generate(self, proposal, workspace_path):
        self.received_proposal = proposal
        self.received_workspace = workspace_path

        changes = []

        for change in proposal.changes:
            target = Path(workspace_path) / change.file_path

            current_content = (
                target.read_text(encoding="utf-8")
                if change.operation == "modify" and target.is_file()
                else None
            )

            changes.append({
                "operation": change.operation,
                "file_path": change.file_path,
                "reason": change.reason,
                "current_content": current_content,
                "proposed_content": change.content,
                "diff": "",
            })

        return {
            "project_name": proposal.project_name,
            "summary": proposal.summary,
            "workspace": str(workspace_path),
            "total_changes": len(proposal.changes),
            "changes": changes,
        }

class FakeExecutor:
    def __init__(self, result=None) -> None:
        self.received_approval = None
        self.received_workspace = None
        self.result = result

    def execute(self, approval, workspace_path, journal=None):
        self.received_approval = approval
        self.received_workspace = workspace_path
        self.received_journal = journal

        if self.result is not None:
            return self.result

        return {
            "results": [
                {
                    "status": "success",
                    "file_path": "src/main.py",
                }
            ]
        }

    def _resolve_target(self, workspace_path, file_path):
        workspace = Path(workspace_path).resolve()
        target = (workspace / file_path).resolve()

        try:
            target.relative_to(workspace)
        except ValueError:
            raise ValueError("File path escapes workspace.")

        return target

@pytest.fixture
def workspace(tmp_path):
    return tmp_path


@pytest.fixture
def plan():
    return {
        "project_name": "Demo Project",
        "description": "A demo project.",
        "technology_stack": ["Python"],
        "requirements": ["Create an application."],
        "development_steps": [
            {
                "step": 1,
                "title": "Create application",
                "description": "Create the application entry point.",
            }
        ],
        "testing_strategy": ["Run automated tests."],
    }


@pytest.fixture
def proposal():
    return DevelopmentProposal(
        project_name="Demo Project",
        summary="Create the application entry point.",
        changes=[
            FileChange(
                operation="create",
                file_path="src/main.py",
                content="print('Hello')\n",
                reason="Create the application entry point.",
            )
        ],
    )


def create_workflow(plan, proposal, executor=None):
    planner = FakePlanner(plan)
    generator = FakeProposalGenerator(proposal)
    previewer = FakePreviewer()
    executor = executor or FakeExecutor()

    workflow = DevelopmentWorkflow(
        planner=planner,
        proposal_generator=generator,
        previewer=previewer,
        executor=executor,
    )

    return workflow, planner, generator, previewer, executor


def test_prepare_builds_pending_development_workflow(
    workspace,
    plan,
    proposal,
):
    workflow, planner, generator, previewer, executor = (
        create_workflow(plan, proposal)
    )

    result = workflow.prepare(
        "Build the demo application.",
        workspace,
    )

    assert result["status"] == ProposalApproval.PENDING
    assert result["plan"] == plan
    assert result["proposal"] == proposal.to_dict()
    assert result["preview"]["total_changes"] == 1

    assert planner.last_instruction == "Build the demo application."
    assert planner.last_workspace == workspace.resolve()
    assert generator.received_plan == plan
    assert previewer.received_proposal is proposal
    assert previewer.received_workspace == workspace.resolve()

    assert workflow.pending_approval is not None
    assert workflow.pending_approval.status == ProposalApproval.PENDING
    assert executor.received_approval is None


def test_approve_changes_pending_status(
    workspace,
    plan,
    proposal,
):
    workflow, _, _, _, _ = create_workflow(plan, proposal)

    workflow.prepare(
        "Build the demo application.",
        workspace,
    )

    result = workflow.approve()

    assert result["status"] == ProposalApproval.APPROVED
    assert workflow.pending_approval.status == ProposalApproval.APPROVED


def test_reject_changes_pending_status(
    workspace,
    plan,
    proposal,
):
    workflow, _, _, _, _ = create_workflow(plan, proposal)

    workflow.prepare(
        "Build the demo application.",
        workspace,
    )

    result = workflow.reject()

    assert result["status"] == ProposalApproval.REJECTED
    assert workflow.pending_approval.status == ProposalApproval.REJECTED


def test_execute_requires_explicit_approval(
    workspace,
    plan,
    proposal,
):
    workflow, _, _, _, executor = create_workflow(plan, proposal)

    workflow.prepare(
        "Build the demo application.",
        workspace,
    )

    with pytest.raises(PermissionError):
        workflow.execute()

    assert executor.received_approval is None


def test_execute_after_approval(
    workspace,
    plan,
    proposal,
):
    workflow, _, _, _, executor = create_workflow(plan, proposal)

    workflow.prepare(
        "Build the demo application.",
        workspace,
    )

    workflow.approve()

    result = workflow.execute()

    assert result["approval_status"] == ProposalApproval.APPROVED
    assert result["execution"]["results"][0]["status"] == "success"
    assert executor.received_approval is workflow.pending_approval
    assert executor.received_workspace == workspace.resolve()
    assert executor.received_journal is not None
    assert Path(result["journal_path"]).is_file()
    assert result["execution_id"] == (
        executor.received_journal.data["execution_id"]
    )

    journal = WorkflowExecutionJournal.load(
        result["journal_path"]
    )

    assert journal.data["status"] == "completed"


def test_prepare_rejects_missing_workspace(
    plan,
    proposal,
    tmp_path,
):
    workflow, _, _, _, _ = create_workflow(plan, proposal)

    missing_workspace = tmp_path / "missing"

    with pytest.raises(FileNotFoundError):
        workflow.prepare(
            "Build the demo application.",
            missing_workspace,
        )


def test_prepare_rejects_file_as_workspace(
    plan,
    proposal,
    tmp_path,
):
    workflow, _, _, _, _ = create_workflow(plan, proposal)

    workspace_file = tmp_path / "workspace.txt"
    workspace_file.write_text("not a directory")

    with pytest.raises(NotADirectoryError):
        workflow.prepare(
            "Build the demo application.",
            workspace_file,
        )


def test_approve_requires_pending_proposal(
    plan,
    proposal,
):
    workflow, _, _, _, _ = create_workflow(plan, proposal)

    with pytest.raises(RuntimeError):
        workflow.approve()


def test_reject_requires_pending_proposal(
    plan,
    proposal,
):
    workflow, _, _, _, _ = create_workflow(plan, proposal)

    with pytest.raises(RuntimeError):
        workflow.reject()


def test_execute_requires_proposal(
    plan,
    proposal,
):
    workflow, _, _, _, _ = create_workflow(plan, proposal)

    with pytest.raises(RuntimeError):
        workflow.execute()

def test_execute_cannot_run_same_approved_proposal_twice(
        workspace,
        plan,
        proposal,
):
    workflow, _, _, _, executor = create_workflow(plan, proposal)

    workflow.prepare(
        "Build the demo application.",
        workspace,
    )

    workflow.approve()

    workflow.execute()

    with pytest.raises(RuntimeError):
        workflow.execute()

    assert executor.received_approval is workflow.pending_approval

def test_execute_rejects_workspace_changes_after_preview(
    workspace,
    plan,
    proposal,
):
    target = workspace / "src" / "main.py"
    target.parent.mkdir()

    target.write_text(
        "print('Original')\n",
        encoding="utf-8",
    )

    proposal.changes[0].operation = "modify"
    proposal.changes[0].content = "print('Updated')\n"

    workflow, _, _, _, executor = create_workflow(plan, proposal)

    workflow.prepare(
        "Update the demo application.",
        workspace,
    )

    target.write_text(
        "print('Changed outside I2A')\n",
        encoding="utf-8",
    )

    workflow.approve()

    with pytest.raises(RuntimeError):
        workflow.execute()

    assert executor.received_approval is None
    assert target.read_text(encoding="utf-8") == (
        "print('Changed outside I2A')\n"
    )

def test_execute_does_not_mark_failed_execution_as_completed(
        workspace,
        plan,
        proposal,
):
    executor = FakeExecutor(
        result={
            "results": [
                {
                    "file_path": "src/main.py",
                    "operation": "create",
                    "status": "failed",
                    "error": "simulated execution failure.",
                }
            ]
        }
    )

    workflow, _, _, _, _ = create_workflow(
        plan,
        proposal,
        executor=executor,
    )

    workflow.prepare(
        "Build the demo application.",
        workspace,
    )

    workflow.approve()

    result = workflow.execute()

    assert result["execution"]["results"][0]["status"] == "failed"
    assert workflow.execution_completed is False

    journal = WorkflowExecutionJournal.load(
        result["journal_path"]
    )

    assert journal.data["status"] == "failed"

def test_execute_does_not_mark_rolled_back_execution_as_completed(
        workspace,
        plan,
        proposal,
):
    executor = FakeExecutor(
        result={
            "results": [
                {
                    "file_path": "src/main.py",
                    "operation": "create",
                    "status": "rolled_back",
                },
                {
                    "file_path": "src/main.py",
                    "operation": "create",
                    "status": "rollback_failed",
                },
            ]
        }
    )

    workflow, _, _, _, _ = create_workflow(
        plan,
        proposal,
        executor=executor,
    )

    workflow.prepare(
        "Build the demo application.",
        workspace,
    )

    workflow.approve()

    result = workflow.execute()

    assert len(result["execution"]["results"]) == 2
    assert workflow.execution_completed is False

def test_inspect_backups_returns_integrity_and_orphaned_files(
    workspace: Path,
    plan: dict,
    proposal: DevelopmentProposal,
) -> None:
    workflow, _, _, _, _ = create_workflow(plan, proposal)

    workflow.prepare("BUild the demo application.", workspace)

    result = workflow.inspect_backups()

    assert result == {
        "backups": [],
        "orphaned_files": [],
    }

def test_prepare_backup_cleanup_creates_pending_approval(
        workspace: Path,
        plan: dict,
        proposal: DevelopmentProposal,
) -> None:
    workflow, _, _, _, _ = create_workflow(plan, proposal)

    workflow.prepare("Build the demo application.", workspace)

    result = workflow.prepare_backup_cleanup()

    assert result["status"] == BackupCleanupApproval.PENDING
    assert result["proposal"]["workspace"] == str(workspace.resolve())
    assert result["proposal"]["files"] == []
    assert workflow.pending_backup_cleanup is not None

def test_backup_cleanup_requires_independent_approval(
        workspace: Path,
        plan: dict,
        proposal: DevelopmentProposal,
) -> None:
    workflow, _, _, _, _ = create_workflow(plan, proposal)

    workflow.prepare("Build the demo application.", workspace)
    workflow.prepare_backup_cleanup()

    assert workflow.pending_backup_cleanup is not None
    assert workflow.pending_backup_cleanup.status == BackupCleanupApproval.PENDING

    with pytest.raises(PermissionError):
        workflow.execute_backup_cleanup()

    result = workflow.approve_backup_cleanup()

    assert result["status"] == BackupCleanupApproval.APPROVED
    assert workflow.pending_backup_cleanup.status == BackupCleanupApproval.APPROVED

def test_reject_backup_cleanup(
        workspace: Path,
        plan: dict,
        proposal: DevelopmentProposal,
) -> None:
    workflow, _, _, _, _ = create_workflow(plan, proposal)

    workflow.prepare("Build the demo application.", workspace)
    workflow.prepare_backup_cleanup()

    result = workflow.reject_backup_cleanup()

    assert result["status"] == BackupCleanupApproval.REJECTED

    with pytest.raises(PermissionError):
        workflow.execute_backup_cleanup()

def test_get_backup_health_returns_health_reports(
        workspace: Path,
        plan: dict,
        proposal: DevelopmentProposal,
) -> None:
    workflow, _, _, _, _ = create_workflow(plan, proposal)

    workflow.prepare("Build the demo application.", workspace)

    result = workflow.get_backup_health()

    assert result["workspace"] == str(workspace.resolve())
    assert result["total_backups"] == 0
    assert result["valid_backups"] == 0
    assert result["invalid_backups"] == 0
    assert result["healthy"] is True

    def test_prepare_backup_retention_creates_pending_approval(
            workspace: Path,
            plan: dict,
            proposal: DevelopmentProposal,
    ) -> None:
        workflow, _, _, _, _ = create_workflow(plan, proposal)

        workflow.prepare("Build the demo application.", workspace)

        result = workflow.prepare_backup_retention(
            BackupRetentionPolicy(max_age_days=30)
        )

        assert result["status"] == BackupRetentionApproval.PENDING
        assert result["proposal"]["workspace"] == str(workspace.resolve())
        assert result["proposal"]["max_age_days"] == 30
        assert result["proposal"]["backups"] == []
        assert result["proposal"]["ages_days"] == []
        assert result["proposal"]["reasons"] == []
        assert workflow.pending_backup_retention is not None
        assert (
            workflow.pending_backup_retention.status
            == BackupRetentionApproval.PENDING
        )

def test_prepare_backup_retention_finds_expired_backup(
        workspace: Path,
        plan: dict,
        proposal: DevelopmentProposal,
) -> None:
    workflow, _, _, _, _ = create_workflow(plan, proposal)

    workflow.prepare("Build the demo application.", workspace)

    backup = workspace / "old.py.i2a-backup"
    backup.write_text("old_content", encoding="utf-8")

    metadata = {
        "created_at": (
            datetime.now(timezone.utc) - timedelta(days=35)
        ).isoformat()
    }

    metadata_path = backup.with_name(
        f"{backup.name}.metadata.json"
    )
    metadata_path.write_text(
        json.dumps(metadata),
        encoding="utf-8",
    )

    result = workflow.prepare_backup_retention(
        BackupRetentionPolicy(max_age_days=30)
    )

    assert result["proposal"]["backups"] == [
        "old.py.i2a-backup"
    ]
    assert result["proposal"]["ages_days"][0] == pytest.approx(
        35,
        abs=0.01,
    )
    assert result["proposal"]["reasons"] == [
        "Backup exceeds the 30-day retention period."
    ]

def test_execute_approved_retention_removes_expired_backup(
        workspace: Path,
        plan: dict,
        proposal: DevelopmentProposal,
) -> None:
    workflow, _, _, _, _ = create_workflow(plan, proposal)

    workflow.prepare("Build the demo application.", workspace)

    backup = workspace / "old.py.i2a-backup"
    content = "old backup content"
    backup.write_text(content, encoding="utf-8")

    checksum = hashlib.sha256(
        content.encode("utf-8")
    ).hexdigest()

    checksum_path = backup.with_name(
        f"{backup.name}.sha256"
    )
    checksum_path.write_text(checksum, encoding="utf-8")

    metadata = {
        "created_at": (
            datetime.now(timezone.utc) - timedelta(days=35)
        ).isoformat()
    }

    metadata_path = backup.with_name(
        f"{backup.name}.metadata.json"
    )
    metadata_path.write_text(
        json.dumps(metadata),
        encoding="utf-8",
    )

    workflow.prepare_backup_retention(
        BackupRetentionPolicy(max_age_days=30)
    )
    workflow.approve_backup_retention()

    result = workflow.execute_backup_retention()

    assert result["approval_status"] == BackupRetentionApproval.APPROVED
    assert result["retention"]["successful"] == [
        "old.py.i2a-backup"
    ]
    assert result["retention"]["failed"] == []

    assert not backup.exists()
    assert not checksum_path.exists()
    assert not metadata_path.exists()
    assert workflow.backup_retention_completed is True

def test_prepare_backup_retention_ignores_recent_backup(
        workspace: Path,
        plan: dict,
        proposal: DevelopmentProposal,
) -> None:
    workflow, _, _, _, _ = create_workflow(plan, proposal)

    workflow.prepare("Build the demo application.", workspace)

    backup = workspace / "recent.py.i2a-backup"
    backup.write_text("recent content", encoding="utf-8")

    metadata = {
        "created_at": (
            datetime.now(timezone.utc) - timedelta(days=5)
        ).isoformat()
    }

    metadata_path = backup.with_name(
        f"{backup.name}.metadata.json"
    )
    metadata_path.write_text(
        json.dumps(metadata),
        encoding="utf-8",
    )

    result = workflow.prepare_backup_retention(
        BackupRetentionPolicy(max_age_days=30)
    )

    assert result["proposal"]["backups"] == []
    assert result["proposal"]["ages_days"] == []
    assert result["proposal"]["reasons"] == []
    assert backup.exists()

def test_approves_backup_retention(
        workspace: Path,
        plan: dict,
        proposal: DevelopmentProposal,
) -> None:
    workflow, _, _, _, _ = create_workflow(plan, proposal)

    workflow.prepare("Build the demo application.", workspace)
    workflow.prepare_backup_retention()

    result = workflow.approve_backup_retention()

    assert result["status"] == BackupRetentionApproval.APPROVED
    assert (
        workflow.pending_backup_retention.status
        == BackupRetentionApproval.APPROVED
    )

def test_rejects_backup_retention(
        workspace: Path,
        plan: dict,
        proposal: DevelopmentProposal,
) -> None:
    workflow, _, _, _, _ = create_workflow(plan, proposal)

    workflow.prepare("Build the demo application.", workspace)
    workflow.prepare_backup_retention()

    result = workflow.reject_backup_retention()

    assert result["status"] == BackupRetentionApproval.REJECTED
    assert (
        workflow.pending_backup_retention.status
        == BackupRetentionApproval.REJECTED
    )

def test_rejected_retention_preserves_expired_backup(
        workspace: Path,
        plan: dict,
        proposal: DevelopmentProposal,
) -> None:
    workflow, _, _, _, _ = create_workflow(plan, proposal)

    workflow.prepare("Build the demo application.", workspace)

    backup = workspace / "old.py.i2a-backup"
    content = "old backup content"
    backup.write_text(content, encoding="utf-8")

    checksum = hashlib.sha256(
        content.encode("utf-8")
    ).hexdigest()

    checksum_path = backup.with_name(
        f"{backup.name}.sha256"
    )
    checksum_path.write_text(checksum, encoding="utf-8")

    metadata = {
        "created_at": (
            datetime.now(timezone.utc) - timedelta(days=35)
        ).isoformat()
    }

    metadata_path = backup.with_name(
        f"{backup.name}.metadata.json"
    )
    metadata_path.write_text(
        json.dumps(metadata),
        encoding="utf-8",
    )

    workflow.prepare_backup_retention(
        BackupRetentionPolicy(max_age_days=30)
    )
    workflow.reject_backup_retention()

    with pytest.raises(PermissionError):
        workflow.execute_backup_retention()

    assert backup.exists()
    assert checksum_path.exists()
    assert metadata_path.exists()
    assert workflow.backup_retention_completed is False

def test_execute_backup_retention_requires_approval(
        workspace: Path,
        plan: dict,
        proposal: DevelopmentProposal,
) -> None:
    workflow, _, _, _, _ = create_workflow(plan, proposal)

    workflow.prepare("Build the demo application.", workspace)
    workflow.prepare_backup_retention()

    with pytest.raises(PermissionError):
        workflow.execute_backup_retention()

def test_execute_approved_backup_retention(
        workspace: Path,
        plan: dict,
        proposal: DevelopmentProposal,
) -> None:
    workflow, _, _, _, _ = create_workflow(plan, proposal)

    workflow.prepare("Build the demo application.", workspace)
    workflow.prepare_backup_retention()

    workflow.approve_backup_retention()

    result = workflow.execute_backup_retention()

    assert result["approval_status"] == BackupRetentionApproval.APPROVED
    assert result["retention"]["successful"] == []
    assert result["retention"]["failed"] == []

def test_execute_backup_retention_cannot_run_twice(
        workspace: Path,
        plan: dict,
        proposal: DevelopmentProposal,
) -> None:
    workflow, _, _, _, _ = create_workflow(plan, proposal)

    workflow.prepare("Build the demo application.", workspace)
    workflow.prepare_backup_retention()
    workflow.approve_backup_retention()

    workflow.execute_backup_retention()

    with pytest.raises(RuntimeError):
        workflow.execute_backup_retention()

def test_prepare_resets_backup_retention_state(
        workspace: Path,
        plan: dict,
        proposal: DevelopmentProposal,
) -> None:
    workflow, _, _, _, _ = create_workflow(plan, proposal)

    workflow.prepare("Build the demo application", workspace)
    workflow.prepare_backup_retention()
    workflow.approve_backup_retention()
    workflow.execute_backup_retention()

    workflow.prepare("Build another demo application.", workspace)

    assert workflow.pending_backup_retention is None
    assert workflow.backup_retention_completed is False

def test_find_incomplete_workflows_through_development_workflow(
    tmp_path,
):
    workspace = tmp_path / "workspace"
    workspace.mkdir()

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

    workflow = DevelopmentWorkflow()

    result = workflow.find_incomplete_workflows(workspace)

    assert result["workflows"] == [str(journal.journal_path)]
    assert result["invalid_journals"] == []


def test_inspect_workflow_recovery_through_development_workflow(
    tmp_path,
):
    workspace = tmp_path / "workspace"
    workspace.mkdir()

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
    journal.set_operation_status(0, "uncertain")

    workflow = DevelopmentWorkflow()

    result = workflow.inspect_workflow_recovery(
        journal.journal_path,
        workspace,
    )

    assert result["execution_id"] == journal.data["execution_id"]
    assert result["status"] == "interrupted"
    assert result["requires_recovery"] is True
    assert len(result["operations_requiring_attention"]) == 1


def test_recovery_inspection_does_not_modify_journal(
    tmp_path,
):
    workspace = tmp_path / "workspace"
    workspace.mkdir()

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

    before = journal.journal_path.read_text(encoding="utf-8")

    workflow = DevelopmentWorkflow()

    workflow.inspect_workflow_recovery(
        journal.journal_path,
        workspace,
    )

    after = journal.journal_path.read_text(encoding="utf-8")

    assert after == before


def test_recovery_inspection_works_without_prepared_proposal(
    tmp_path,
):
    workspace = tmp_path / "workspace"
    workspace.mkdir()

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

    workflow = DevelopmentWorkflow()

    result = workflow.find_incomplete_workflows(workspace)

    assert result["workflows"] == [str(journal.journal_path)]
