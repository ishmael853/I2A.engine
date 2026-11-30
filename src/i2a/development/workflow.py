from pathlib import Path

from i2a.development.planner import DevelopmentPlanner
from i2a.development.proposal_generator import (
    DevelopmentProposalGenerator
)
from i2a.development.proposal_validator import ProposalValidator
from i2a.development.preview import FileChangePreview
from i2a.development.approval import ProposalApproval
from i2a.development.file_executor import FileChangeExecutor
from i2a.development.backup_manager import BackupManager
from i2a.development.backup_cleanup import (
    BackupCleanupManager,
    BackupCleanupApproval,
)
from i2a.development.backup_cleanup_executor import (
    BackupCleanupExecutor,
)
from i2a.development.retention_policy import BackupRetentionPolicy
from i2a.development.retention_proposal import BackupRetentionProposal
from i2a.development.retention_approval import BackupRetentionApproval
from i2a.development.retention_executor import BackupRetentionExecutor
from i2a.development.workflow_execution_journal import (
    WorkflowExecutionJournal,
)
from i2a.development.workflow_recovery import (
    DevelopmentWorkflowRecovery,
)

class DevelopmentWorkflow:
    """Coordinates the complete AI-assisted development workflow."""

    def __init__(
            self,
            planner: DevelopmentPlanner | None = None,
            proposal_generator: DevelopmentProposalGenerator | None = None,
            validator: ProposalValidator | None = None,
            previewer: FileChangePreview | None = None,
            executor: FileChangeExecutor | None = None,
    ) -> None:
        self.validator = validator or ProposalValidator()

        self.planner = planner or DevelopmentPlanner()

        self.proposal_generator = (
            proposal_generator
            or DevelopmentProposalGenerator(
                validator=self.validator
            )
        )

        self.previewer = (
            previewer
            or FileChangePreview(self.validator)
        )

        self.executor = (
            executor
            or FileChangeExecutor(self.validator)
        )

        self.pending_approval: ProposalApproval | None = None
        self.workspace_path: Path | None = None
        self.preview: dict | None = None
        self.execution_completed = False
        self.pending_backup_cleanup: BackupCleanupApproval | None = None
        self.backup_cleanup_completed = False
        self.pending_backup_retention: BackupRetentionApproval | None = None
        self.backup_retention_completed = False

    def prepare(
            self,
            instruction: str,
            workspace_path: str | Path,
    ) -> dict:
        """Generate a development plan and review proposed changes."""

        if not isinstance(instruction, str) or not instruction.strip():
            raise ValueError(
                "Development instruction cannot be empty."
            )

        workspace = Path(workspace_path).expanduser().resolve()

        if not workspace.exists():
            raise FileNotFoundError(
                f"Workspace does not exist: {workspace}"
            )

        if not workspace.is_dir():
            raise NotADirectoryError(
                f"Workspace must be a directory: {workspace}"
            )

        self.pending_approval = None
        self.workspace_path = None
        self.preview = None
        self.execution_completed = False
        self.pending_backup_cleanup = None
        self.backup_cleanup_completed = False
        self.pending_backup_retention = None
        self.backup_retention_completed = False

        plan = self.planner.create_plan(
            instruction,
            workspace,
        )

        proposal = self.proposal_generator.generate(plan)

        self.validator.validate(proposal)

        preview = self.previewer.generate(
            proposal,
            workspace,
        )

        approval = ProposalApproval(proposal)

        self.pending_approval = approval
        self.workspace_path = workspace
        self.preview = preview

        return {
            "status": ProposalApproval.PENDING,
            "plan": plan,
            "proposal": proposal.to_dict(),
            "preview": preview,
        }

    def inspect_backups(self) -> dict:
        """Inspect backup integrity and identify orphaned files."""

        if self.workspace_path is None:
            raise RuntimeError(
                "No workspace is associated with the workflow"
            )

        manager = BackupManager(self.workspace_path)

        return {
            "backups": manager.inspect_backups(),
            "orphaned_files": manager.find_orphaned_files(),
        }

    def get_backup_health(self) -> dict:
        """Return a summary of backup health."""

        if self.workspace_path is None:
            raise RuntimeError(
                "No workspace is associated with the workflow."
            )

        manager = BackupManager(self.workspace_path)

        return manager.create_health_report().to_dict()

    def find_incomplete_workflows(
        self,
        workspace_path: str | Path | None = None,
    ) -> dict:
        """Find incomplete workflows and report invalid journals."""

        workspace = (
            Path(workspace_path).expanduser().resolve()
            if workspace_path is not None
            else self.workspace_path
        )

        if workspace is None:
            raise RuntimeError(
                "No workspace is associated with the workflow."
            )

        recovery = DevelopmentWorkflowRecovery(workspace)

        journals = recovery.find_incomplete_workflows()

        return {
            "workflows": [
                str(journal)
                for journal in journals
            ],
            "invalid_journals": recovery.invalid_journals,
        }

    def inspect_workflow_recovery(
        self,
        journal_path: str | Path,
        workspace_path: str | Path | None = None,
    ) -> dict:
        """Inspect a workflow journal without modifying it."""

        workspace = (
            Path(workspace_path).expanduser().resolve()
            if workspace_path is not None
            else self.workspace_path
        )

        if workspace is None:
            raise RuntimeError(
                "No workspace is associated with the workflow."
            )

        recovery = DevelopmentWorkflowRecovery(workspace)

        return recovery.inspect_workflow(journal_path)

    def prepare_backup_cleanup(self) -> dict:
        """Prepare a backup proposal for independent approval."""

        if self.workspace_path is None:
            raise RuntimeError(
                "No workspace is associated with the workflow."
            )

        manager = BackupCleanupManager(self.workspace_path)
        proposal = manager.create_proposal()

        approval = BackupCleanupApproval(proposal)

        self.pending_backup_cleanup = approval
        self.backup_cleanup_completed = False

        return approval.to_dict()

    def prepare_backup_retention(
            self,
            policy: BackupRetentionPolicy | None = None,
    ) -> dict:
        """Prepare expired backups for independent approval."""

        if self.workspace_path is None:
            raise RuntimeError(
                "No workspace is associated with the workflow."
            )

        policy = policy or BackupRetentionPolicy()

        manager = BackupManager(self.workspace_path)

        expired_backups = manager.find_expired_backups(
            policy.max_age_days
        )

        proposal = BackupRetentionProposal(
            workspace=str(self.workspace_path),
            max_age_days=policy.max_age_days,
            backups=[
                item["backup"]
                for item in expired_backups
            ],
            ages_days=[
                item["age_seconds"] / (24 * 60 * 60)
                for item in expired_backups
            ],
            reasons=[
                f"Backup exceeds the {policy.max_age_days}-day retention period."
                for _ in expired_backups
            ],
        )

        approval = BackupRetentionApproval(proposal)

        self.pending_backup_retention = approval
        self.backup_retention_completed = False

        return approval.to_dict()

    def approve_backup_cleanup(self) -> dict:
        """Approve the pending backup cleanup proposal."""

        if self.pending_backup_cleanup is None:
            raise RuntimeError(
                "There is no pending backup cleanup proposal."
            )

        self.pending_backup_cleanup.approve()

        return self.pending_backup_cleanup.to_dict()

    def approve_backup_retention(self) -> dict:
        """Approve the pending backup retention proposal."""

        if self.pending_backup_retention is None:
            raise RuntimeError(
                "There is no pending backup retention proposal."
            )

        self.pending_backup_retention.approve()

        return self.pending_backup_retention.to_dict()

    def reject_backup_cleanup(self) -> dict:
        """Reject the pending backup cleanup proposal."""

        if self.pending_backup_cleanup is None:
            raise ValueError(
                "There is no pending backup cleanup proposal."
            )

        self.pending_backup_cleanup.reject()

        return self.pending_backup_cleanup.to_dict()

    def reject_backup_retention(self) -> dict:
        """Reject the pending backup retention proposal."""

        if self.pending_backup_retention is None:
            raise ValueError(
                "There is no pending backup retention proposal."
            )

        self.pending_backup_retention.reject()

        return self.pending_backup_retention.to_dict()


    def approve(self) -> dict:
        """Approve the pending development proposal."""

        if self.pending_approval is None:
            raise RuntimeError(
                "There is no pending development proposal."
            )

        self.pending_approval.approve()

        return self.pending_approval.to_dict()

    def reject(self) -> dict:
        """Reject the pending development proposal."""

        if self.pending_approval is None:
            raise RuntimeError(
                "There is no pending development proposal."
            )

        self.pending_approval.reject()

        return self.pending_approval.to_dict()

    def _verify_preview(self) -> None:
        """Ensure workspace files have not changed since preview."""

        if self.preview is None or self.workspace_path is None:
            raise RuntimeError(
                "No valid preview available."
            )

        preview_changes = self.preview.get("changes", [])

        if len(preview_changes) != len(
            self.pending_approval.proposal.changes
        ):
            raise RuntimeError(
                "Preview does not match the development proposal."
            )

        for change, preview_change in zip(
            self.pending_approval.proposal.changes,
            preview_changes,
        ):

            if (
                preview_change.get("operation") != change.operation
                or preview_change.get("file_path") != change.file_path
            ):
                raise RuntimeError(
                    "Preview does not match the development proposal."
                )
            
            target = self.executor._resolve_target(
                self.workspace_path,
                change.file_path,
            )

            if change.operation == "create":
                if target.exists():
                    raise RuntimeError(
                        f"Workspace changed after preview: "
                        f"{change.file_path} already exists."
                    )
                

            elif change.operation == "modify":
                if not target.is_file():
                    raise RuntimeError(
                        f"Workspace changed after preview: "
                        f"{change.file_path} is missing."
                    )

                current_content = target.read_text(
                    encoding="utf-8"
                )

                if current_content != preview_change["current_content"]:
                    raise RuntimeError(
                        f"Workspace changed after preview: "
                        f"{change.file_path} was modified."
                    )

    def execute_backup_cleanup(self) -> dict:
        """Execute the approved backup cleanup proposal."""

        if self.pending_backup_cleanup is None:
            raise RuntimeError(
                "There is no backup cleanup proposal to execute."
            )

        if self.backup_cleanup_completed:
            raise RuntimeError(
                "The backup cleanup proposal has already been executed."
            )

        if (
            self.pending_backup_cleanup.status
            != BackupCleanupApproval.APPROVED
        ):
            raise PermissionError(
                "The backup cleanup proposal has not been approved."
            )

        if self.workspace_path is None:
            raise RuntimeError(
                "No workspace is associated with the workflow."
            )

        executor = BackupCleanupExecutor(self.workspace_path)

        result = executor.execute(
            self.pending_backup_cleanup
        )

        self.backup_cleanup_completed = (
            bool(result.get("successful"))
            and not result.get("failed")
        )

        return {
            "approval_status": self.pending_backup_cleanup.status,
            "cleanup": result,
        }

    def execute_backup_retention(self) -> dict:
        """Execute the approved backup retention proposal."""

        if self.pending_backup_retention is None:
            raise RuntimeError(
                "There is no backup retention proposal to execute."
            )

        if self.backup_retention_completed:
            raise RuntimeError(
                "The backup retention proposal has already been executed."
            )

        if (
            self.pending_backup_retention.status
            != BackupRetentionApproval.APPROVED
        ):
            raise PermissionError(
                "The backup retention proposal has not been approved."
            )

        if self.workspace_path is None:
            raise RuntimeError(
                "No workspace is associated with the workflow."
            )

        executor = BackupRetentionExecutor(self.workspace_path)

        result = executor.execute(
            self.pending_backup_retention
        )

        self.backup_retention_completed = not result.get("failed")

        return {
            "approval_status": self.pending_backup_retention.status,
            "retention": result,
        }

    def execute(self) -> dict:
        """Execute the approved development proposal."""

        if self.pending_approval is None:
            raise RuntimeError(
                "There is no development proposal to execute."
            )

        if self.execution_completed:
            raise RuntimeError(
                "The development proposal has already been executed."
            )

        if self.pending_approval.status != ProposalApproval.APPROVED:
            raise PermissionError(
                "The development proposal has not been approved."
            )

        if self.workspace_path is None:
            raise RuntimeError(
                "No workspace is associated with the proposal."
            )

        self._verify_preview()

        journal_operations = [
            {
                "operation": change.operation,
                "file_path": change.file_path,
            }
            for change in self.pending_approval.proposal.changes
        ]

        journal = WorkflowExecutionJournal.create(
            self.workspace_path,
            self.pending_approval.proposal.project_name,
            journal_operations,
        )

        journal.set_workflow_status("in_progress")

        try:
            result = self.executor.execute(
                self.pending_approval,
                self.workspace_path,
                journal=journal,
            )

            statuses = [
                item.get("status")
                for item in result.get("results", [])
            ]

            self.execution_completed = (
                bool(statuses)
                and all(status == "success" for status in statuses)
            )

            journal.set_workflow_status(
                "completed" if self.execution_completed else "failed"
            )

        except Exception:
            journal.set_workflow_status("failed")
            raise

        return {
            "approval_status": self.pending_approval.status,
            "execution": result,
            "journal_path": str(journal.journal_path),
            "execution_id": journal.data["execution_id"],
        }