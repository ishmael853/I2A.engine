import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


@dataclass(frozen=True)
class BackupTransaction:
    """Describe the files belonging to one backup transaction."""

    target: Path
    backup: Path
    checksum: Path
    metadata: Path
    marker: Path

    @classmethod
    def create(cls, target: Path) -> "BackupTransaction":
        """Create transaction paths from the original target."""

        backup = target.with_name(f"{target.name}.i2a-backup")
        checksum = backup.with_name(f"{backup.name}.sha256")
        metadata = backup.with_name(f"{backup.name}.metadata.json")
        marker = backup.with_name(f"{backup.name}.transaction.json")

        return cls(
            target=target,
            backup=backup,
            checksum=checksum,
            metadata=metadata,
            marker=marker,
        )

    def begin(self) -> None:
        """Persist a marker indicating backup creation has started."""

        transaction_data = {
            "target": str(self.target),
            "backup": str(self.backup),
            "checksum": str(self.checksum),
            "metadata": str(self.metadata),
            "status": "in_progress",
            "created_at": datetime.now(timezone.utc).isoformat(),
        }

        self.marker.write_text(
            json.dumps(transaction_data, indent=4),
            encoding="utf-8",
        )

    def complete(self) -> None:
        """Remove the marker after successful backup creation."""

        self.marker.unlink(missing_ok=True)

    @staticmethod
    def find_incomplete(directory: Path) -> list[Path]:
        """Find transaction markers left by interrupted operations."""

        if not directory.exists():
            return []

        return sorted(directory.glob("*.i2a-backup.transaction.json"))

    @staticmethod
    def load_marker(marker: Path) -> dict:
        """Load and validate an incomplete transaction marker."""

        data = json.loads(marker.read_text(encoding="utf-8"))

        required_fields = {
            "target",
            "backup",
            "checksum",
            "metadata",
            "status",
            "created_at",
        }

        if not isinstance(data, dict):
            raise ValueError("Invalid transaction marker format.")

        if not required_fields.issubset(data):
            raise ValueError("Transaction marker is missing required fields.")

        if data["status"] != "in_progress":
            raise ValueError("Transaction marker has an invalid status.")

        return data
