"""Contact registry: resolve contact IDs to email addresses and phone numbers.

Email and phone tools see only allowed {id, name} pairs, never raw addresses
or numbers. This defends against prompt injection — an attacker can't trick
the agent into sending to an unknown address because only registered contact
IDs are accepted.

Usage:
    from hermes_cli.contacts import Contacts

    contacts = Contacts()  # loads from hermes_cli/contacts.json
    resolved = contacts.resolve("aaron")
    # -> {"id": "aaron", "name": "Aaron de Montmorency", "email": "aaron@example.com", "phone": "+12533434459"}

    # Validate a contact ID
    if contacts.is_valid("tiffany"):
        ...
"""

import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

DEFAULT_CONTACTS_FILE = Path(__file__).parent / "contacts.json"


class ContactError(Exception):
    """Raised when a contact ID cannot be resolved."""


class Contacts:
    """Registry of allowed contacts with ID-based resolution."""

    def __init__(self, contacts_file: Optional[Path] = None):
        """Load contacts from a JSON file.

        Args:
            contacts_file: Path to contacts JSON file. Defaults to
                hermes_cli/contacts.json bundled with the install.
        """
        self._file = contacts_file or DEFAULT_CONTACTS_FILE
        self._contacts: dict[str, dict[str, Any]] = {}
        self._load()

    def _load(self) -> None:
        """Load the contacts JSON file."""
        if not self._file.exists():
            logger.warning("Contacts file not found: %s", self._file)
            return

        try:
            with open(self._file, "r", encoding="utf-8") as f:
                data = json.load(f)
            for contact in data.get("contacts", []):
                cid = contact.get("id")
                if cid:
                    self._contacts[cid] = contact
            logger.info("Loaded %d contacts from %s", len(self._contacts), self._file)
        except (json.JSONDecodeError, OSError) as e:
            logger.error("Failed to load contacts from %s: %s", self._file, e)

    def resolve(self, contact_id: str) -> dict[str, Any]:
        """Resolve a contact ID to its full record.

        Args:
            contact_id: The contact ID (e.g. "aaron", "tiffany").

        Returns:
            The contact record dict with id, name, and optional email/phone.

        Raises:
            ContactError: If the contact ID is not registered.
        """
        contact = self._contacts.get(contact_id)
        if contact is None:
            raise ContactError(
                f"Unknown contact ID: {contact_id!r}. "
                f"Known contacts: {', '.join(sorted(self._contacts.keys()))}"
            )
        return contact

    def is_valid(self, contact_id: str) -> bool:
        """Check if a contact ID is registered."""
        return contact_id in self._contacts

    def list_ids(self) -> list[str]:
        """Return all registered contact IDs, sorted."""
        return sorted(self._contacts.keys())

    def get_email(self, contact_id: str) -> Optional[str]:
        """Get the email address for a contact ID, if any."""
        contact = self.resolve(contact_id)
        return contact.get("email")

    def get_phone(self, contact_id: str) -> Optional[str]:
        """Get the phone number for a contact ID, if any."""
        contact = self.resolve(contact_id)
        return contact.get("phone")

    def reload(self) -> None:
        """Reload contacts from disk."""
        self._contacts = {}
        self._load()
