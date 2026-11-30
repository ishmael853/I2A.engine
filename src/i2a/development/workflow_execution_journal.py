import json
import os
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

class WorkflowExecutionJournal:
    """Persist the progress of a development workflow execution."""

    SCHEMA_VERSION = 1

    WORKFLOW_STATUSES = {
        "pending",
        "in_progress",
        "completed",
        "failed",
        "interrupted",
    }

    OPERATION_STATUSES = {
        "pending",
        "in_progress",
        "success",
        "failed",
        "rolled_back",
        "rollback_failed",
        "uncertain",
    }

    def __init__(self, journal_path: Path, data: dict) -> None:
        self.journal_path = Path(journal_path)
        self.data = data

    @classmethod
    def create(
        cls,
        workspace_path: Path,
        project_name: str,
        operations: list[dict],
    ) -> "WorkflowExecutionJournal":
        """Create the persist a new workflow execution journal."""

        workspace = Path(workspace_path).resolve(strict=True)

        if not workspace.is_dir():
            raise ValueError("Workspace must be an existing directory.")

        if not isinstance(project_name, str) or not project_name.strip():
            raise ValueError("Project name must be a non-empty string.")

        if not isinstance(operations, list):
            raise TypeError("Operations must be provided as a list.")

        execution_id = uuid.uuid4().hex

        journal_directory = workspace / ".i2a-workflows"
        journal_directory.mkdir(exist_ok=True)

        if journal_directory.is_symlink():
            raise ValueError("Journal directory cannot be a symbolic link.")

        journal_path = (
            journal_directory / f"{execution_id}.json"
        )

        operation_records = []

        for index, operation in enumerate(operations):
            if not isinstance(operation, dict):
                raise TypeError("Each operation must be a dictionary.")

            operation_type = operation.get("operation")
            file_path = operation.get("file_path")

            if operation_type not in {"create", "modify"}:
                raise ValueError("Usupported operation type.")

            if not isinstance(file_path, str) or not file_path.strip():
                raise ValueError("Operation file path must be a string.")

            operation_records.append({
                "index": index,
                "operation": operation_type,
                "file_path": file_path,
                "status": "pending",
                "before_checksum": None,
                "expected_checksum": None,
                "backup_path": None,
                "updated_at": cls._timestamp(),
            })

        data = {
            "schema_version": cls.SCHEMA_VERSION,
            "execution_id": execution_id,
            "project_name": project_name,
            "workspace": str(workspace),
            "status": "pending",
            "created_at": cls._timestamp(),
            "updated_at": cls._timestamp(),
            "operations": operation_records,
        }

        journal = cls(journal_path, data)
        journal.save()

        return journal

    @staticmethod
    def _timestamp() -> str:
        return datetime.now(timezone.utc).isoformat()

    def save(self) -> None:
        """Atomically persist the current journal state."""

        self._validate_data(self.data)

        self.journal_path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        if self.journal_path.parent.is_symlink():
            raise ValueError("journal directory cannot be a symbolic link.")

        self.data["updated_at"] = self._timestamp()

        temporary_path = None

        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self.journal_path.parent,
                prefix=f".{self.journal_path.name}.",
                suffix=".tmp",
                delete=False,
            ) as temporary_file:
                temporary_path = Path(temporary_file.name)

                json.dump(
                    self.data,
                    temporary_file,
                    indent=4,
                )

                temporary_file.flush()
                os.fsync(temporary_file.fileno())

            os.replace(temporary_path, self.journal_path)

        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)

    def set_workflow_status(self, status: str) -> None:
        """Update the overall workflow status."""

        if status not in self.WORKFLOW_STATUSES:
            raise ValueError("Invalid workflow status.")

        self.data["status"] = status
        self.save()

    def set_operation_status(
        self,
        operation_index: int,
        status: str,
        *,
        before_checksum: str | None = None,
        expected_checksum: str | None = None,
        backup_path: str | None = None,
    ) -> None:
        """Update one operation and persists its progress."""

        if status not in self.OPERATION_STATUSES:
            raise ValueError("Invalid operations status.")

        operations = self.data["operations"]

        if (
            not isinstance(operation_index, int)
            or isinstance(operation_index, bool)
            or operation_index < 0
            or operation_index >= len(operations)
        ):
            raise IndexError("Operation index is out of range.")

        operation = operations[operation_index]

        operation["status"] = status
        operation["updated_at"] = self._timestamp()

        if before_checksum is not None:
            operation["before_checksum"] = before_checksum

        if expected_checksum is not None:
            operation["expected_checksum"] = expected_checksum

        if backup_path is not None:
            operation["backup_path"] = backup_path

        self.save()

    @classmethod
    def load(cls, journal_path: Path) -> "WorkflowExecutionJournal":
        """Load and validate an existing workflow journal."""

        journal_path = Path(journal_path)

        if journal_path.is_symlink():
            raise ValueError("Journal file cannot be a symbolic link.")

        data = json.loads(
            journal_path.read_text(encoding="utf-8")
        )

        cls._validate_data(data)

        workspace = Path(data["workspace"]).resolve(strict=True)
        journal_directory = workspace / ".i2a-workflows"

        if journal_path.resolve().parent != journal_directory.resolve():
            raise ValueError("Journal is outside its expected directory.")

        return cls(journal_path, data)

    @classmethod
    def _validate_data(cls, data: dict) -> None:
        """Validate the journal structure and supported statuses."""

        if not isinstance(data, dict):
            raise ValueError("Invalid workflow journal format.")

        required_fields = {
            "schema_version",
            "execution_id",
            "project_name",
            "workspace",
            "status",
            "created_at",
            "updated_at",
            "operations",
        }

        if not required_fields.issubset(data):
            raise ValueError("Workflow journal is missing required fields.")

        if data["schema_version"] != cls.SCHEMA_VERSION:
            raise ValueError("Unsupported workflow journal version.")

        if not isinstance(data["execution_id"], str) or not data["execution_id"]:
            raise ValueError("Invalid execution ID.")

        if not isinstance(data["project_name"], str) or not data["project_name"]:
            raise ValueError("Invalid project name.")

        if not isinstance(data["workspace"], str) or not data["workspace"]:
            raise ValueError("Invalid workspace path.")

        if data["status"] not in cls.WORKFLOW_STATUSES:
            raise ValueError("Invalid workflow status.")

        if not isinstance(data["operations"], list):
            raise ValueError("Invalid operations list.")

        for index, operation in enumerate(data["operations"]):
            if not isinstance(operation, dict):
                raise ValueError("Invalid operation record.")

            if operation.get("index") != index:
                raise ValueError("Invalid operation index.")

            if operation.get("operation") not in {"create", "modify"}:
                raise ValueError("Invalid operation type.")

            if (
                not isinstance(operation.get("file_path"), str)
                or not operation["file_path"]
            ):
                raise ValueError("Invalid operation file path.")

            if operation.get("status") not in cls.OPERATION_STATUSES:
                raise ValueError("Invalid operation status.")