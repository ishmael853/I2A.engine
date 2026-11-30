from pathlib import Path

from i2a.development.backup_transaction import BackupTransaction


class BackupTransactionRecovery:
    """Inspect interrupted backup transactions safely."""

    def __init__(self, workspace_path: str | Path) -> None:
        self.workspace = Path(workspace_path).expanduser().resolve()

        if not self.workspace.exists():
            raise FileNotFoundError(f"Workspace does not exist: {self.workspace}")

        if not self.workspace.is_dir():
            raise NotADirectoryError(f"Workspace must be a directory: {self.workspace}")

    def find_incomplete_transactions(self) -> list[Path]:
        """Find transaction markers throughout the workspace."""

        markers = []

        for directory in [
            self.workspace,
            *(
                path
                for path in self.workspace.rglob("*")
                if path.is_dir() and not path.is_symlink()
            ),
        ]:
            markers.extend(BackupTransaction.find_incomplete(directory))

        return sorted(set(markers))

    def validate_transaction_marker(self, marker: Path) -> dict:
        """Validate transaction marker paths before recovery."""

        marker = Path(marker)

        if marker.is_symlink():
            raise ValueError(
                "Symbolic link transaction markers are not allowed."
            )

        resolved_marker = marker.resolve()

        if not resolved_marker.is_relative_to(self.workspace):
            raise ValueError(
                "Transaction marker escapes the selected workspace."
            )

        data = BackupTransaction.load_marker(resolved_marker)

        target = Path(data["target"])
        backup = Path(data["backup"])
        checksum = Path(data["checksum"])
        metadata = Path(data["metadata"])

        expected = BackupTransaction.create(target)

        if (
            backup != expected.backup
            or checksum != expected.checksum
            or metadata != expected.metadata
            or resolved_marker != expected.marker.resolve()
        ):
            raise ValueError(
                "Transaction marker contains inconsistent file paths."
            )

        for path in (target, backup, checksum, metadata):
            if not path.is_absolute():
                raise ValueError(
                    "Transaction paths must be absolute."
                )

            if not path.resolve().is_relative_to(self.workspace):
                raise ValueError(
                    "Transaction path escapes the selected workspace."
                )

            if path.is_symlink():
                raise ValueError(
                    "Symbolic links are not allowed in transaction paths."
                )

        return data

    def inspect_transaction(self, marker: Path) -> dict:
        """Inspect the state of an incomplete backup transaction."""

        data = self.validate_transaction_marker(marker)

        target = Path(data["target"])
        backup = Path(data["backup"])
        checksum = Path(data["checksum"])
        metadata = Path(data["metadata"])

        missing = [
            str(path)
            for path in (backup, checksum, metadata)
            if not path.exists()
        ]

        if missing:
            return {
                "marker": str(marker),
                "target": str(target),
                "status": "incomplete",
                "missing": missing,
            }

        if (
            backup.is_symlink()
            or checksum.is_symlink()
            or metadata.is_symlink()
        ):
            return {
                "marker": str(marker),
                "target": str(target),
                "status": "invalid",
                "error": "Symbolic links are not allowed in backup files."
            }

        try:
            from i2a.development.backup_manager import BackupManager

            manager = BackupManager(self.workspace)

            manager.verify_backup(
                backup.relative_to(self.workspace)
            )

        except (OSError, ValueError) as error:
            return {
                "marker": str(marker),
                "target": str(target),
                "status": "invalid",
                "error": str(error),
            }

        return {
            "marker": str(marker),
            "target": str(target),
            "backup": str(backup),
            "checksum": str(checksum),
            "metadata": str(metadata),
            "status": "complete",
        }

    def recover_transaction(self, marker: Path) -> dict:
        """Safely recover an interrupted backup transaction."""

        result = self.inspect_transaction(marker)

        if result["status"] == "invalid":
            return result

        marker_path = Path(result["marker"])

        if result["status"] == "incomplete":
            data = self.validate_transaction_marker(marker_path)

            target = Path(data["target"])
            backup = Path(data["backup"])
            checksum = Path(data["checksum"])
            metadata = Path(data["metadata"])

            for path in (backup, checksum, metadata):
                if path.exists():
                    path.unlink()

            marker_path.unlink(missing_ok=True)

            return {
                "marker": str(marker_path),
                "target": str(target),
                "status": "recovered",
                "action": "removed_incomplete_transaction",
            }

        if result["status"] == "complete":
            marker_path.unlink(missing_ok=True)

            return {
                "marker": str(marker_path),
                "target": result["target"],
                "status": "recovered",
                "action": "removed_completed_transaction_marker",
            }

        return {
            "marker": str(marker_path),
            "target": result.get("target"),
            "status": "invalid",
            "error": "Unknown transaction inspection status."
        }