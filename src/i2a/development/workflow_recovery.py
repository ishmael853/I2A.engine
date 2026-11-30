from pathlib import Path

from i2a.development.workflow_execution_journal import (
    WorkflowExecutionJournal,
)


class DevelopmentWorkflowRecovery:
    """Inspect interrupted development workflows safely."""

    INCOMPLETE_WORKFLOW_STATUSES = {
        "in_progress",
        "interrupted",
    }

    ATTENTION_OPERATION_STATUSES = {
        "pending",
        "in_progress",
        "uncertain",
        "rollback_failed",
    }

    def __init__(self, workspace_path: str | Path) -> None:
        self.workspace = Path(workspace_path).expanduser().resolve()

        if not self.workspace.exists():
            raise FileNotFoundError(f"Workspace does not exist: {self.workspace}")

        if not self.workspace.is_dir():
            raise NotADirectoryError(f"Workspace must be a directory: {self.workspace}")

        self.invalid_journals: list[dict] = []

    def find_incomplete_workflows(self) -> list[Path]:
        """Find incomplete workflows and record invalid journals."""

        journal_directory = self.workspace / ".i2a-workflows"

        self.invalid_journals = []

        if not journal_directory.exists():
            return []

        if journal_directory.is_symlink():
            raise ValueError("Workflow journal directory cannot be a symbolic link.")

        if not journal_directory.is_dir():
            raise ValueError("Workflow journal path must be a directory.")

        journals = []

        for journal_path in journal_directory.glob("*.json"):
            try:
                if journal_path.is_symlink():
                    raise ValueError("Symbolic link workflow journals are not allowed.")

                resolved_journal = journal_path.resolve()

                if not resolved_journal.is_relative_to(self.workspace):
                    raise ValueError("Workflow journal escapes the selected workspace.")

                journal = WorkflowExecutionJournal.load(resolved_journal)

                if journal.data["status"] in self.INCOMPLETE_WORKFLOW_STATUSES:
                    journals.append(resolved_journal)

            except (OSError, ValueError) as error:
                self.invalid_journals.append(
                    {
                        "journal": str(journal_path),
                        "status": "invalid",
                        "error": str(error),
                    }
                )

        return sorted(journals)

    def inspect_workflow(self, journal_path: str | Path) -> dict:
        """Inspect a workflow journal without modifying it."""

        journal_path = Path(journal_path)

        if journal_path.is_symlink():
            raise ValueError("Symbolic link workflow journals are not allowed.")

        resolved_journal = journal_path.resolve()

        if not resolved_journal.is_relative_to(self.workspace):
            raise ValueError("Workflow journal escapes the selected workspace.")

        journal = WorkflowExecutionJournal.load(resolved_journal)

        operations_requiring_attention = [
            operation
            for operation in journal.data["operations"]
            if operation["status"] in self.ATTENTION_OPERATION_STATUSES
        ]

        return {
            "journal": str(resolved_journal),
            "execution_id": journal.data["execution_id"],
            "project_name": journal.data["project_name"],
            "workspace": journal.data["workspace"],
            "status": journal.data["status"],
            "created_at": journal.data["created_at"],
            "updated_at": journal.data["updated_at"],
            "operations": journal.data["operations"],
            "operations_requiring_attention": (operations_requiring_attention),
            "requires_recovery": (
                journal.data["status"] in self.INCOMPLETE_WORKFLOW_STATUSES
                or bool(operations_requiring_attention)
            ),
        }
