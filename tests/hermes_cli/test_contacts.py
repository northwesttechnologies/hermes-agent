"""Tests for the contact registry (Sapphire port #7: Contacts by ID)."""

import json
import pytest
from pathlib import Path
from hermes_cli.contacts import Contacts, ContactError


@pytest.fixture
def sample_contacts(tmp_path):
    """Create a sample contacts file for testing."""
    data = {
        "contacts": [
            {"id": "aaron", "name": "Aaron", "email": "aaron@test.com", "phone": "+15551234567"},
            {"id": "tiffany", "name": "Tiffany", "email": "tiffany@test.com", "phone": "+15559876543"},
            {"id": "bob", "name": "Bob", "email": "bob@test.com"},
        ]
    }
    path = tmp_path / "contacts.json"
    path.write_text(json.dumps(data))
    return path


def test_load_contacts(sample_contacts):
    """Contacts should load from the JSON file."""
    c = Contacts(contacts_file=sample_contacts)
    assert len(c.list_ids()) == 3
    assert "aaron" in c.list_ids()
    assert "tiffany" in c.list_ids()
    assert "bob" in c.list_ids()


def test_resolve_contact(sample_contacts):
    """resolve() should return the full contact record."""
    c = Contacts(contacts_file=sample_contacts)
    contact = c.resolve("aaron")
    assert contact["id"] == "aaron"
    assert contact["name"] == "Aaron"
    assert contact["email"] == "aaron@test.com"
    assert contact["phone"] == "+15551234567"


def test_resolve_unknown_contact(sample_contacts):
    """resolve() should raise ContactError for unknown IDs."""
    c = Contacts(contacts_file=sample_contacts)
    with pytest.raises(ContactError) as exc_info:
        c.resolve("unknown")
    assert "Unknown contact ID" in str(exc_info.value)
    assert "unknown" in str(exc_info.value)


def test_is_valid(sample_contacts):
    """is_valid() should return True for known IDs, False otherwise."""
    c = Contacts(contacts_file=sample_contacts)
    assert c.is_valid("aaron") is True
    assert c.is_valid("unknown") is False


def test_get_email(sample_contacts):
    """get_email() should return the email address."""
    c = Contacts(contacts_file=sample_contacts)
    assert c.get_email("aaron") == "aaron@test.com"
    assert c.get_email("tiffany") == "tiffany@test.com"


def test_get_phone(sample_contacts):
    """get_phone() should return the phone number."""
    c = Contacts(contacts_file=sample_contacts)
    assert c.get_phone("aaron") == "+15551234567"
    assert c.get_phone("tiffany") == "+15559876543"


def test_contact_without_phone(sample_contacts):
    """get_phone() should return None if no phone is set."""
    c = Contacts(contacts_file=sample_contacts)
    assert c.get_phone("bob") is None


def test_list_ids_sorted(sample_contacts):
    """list_ids() should return sorted IDs."""
    c = Contacts(contacts_file=sample_contacts)
    ids = c.list_ids()
    assert ids == sorted(ids)


def test_missing_file(tmp_path):
    """Contacts should handle a missing file gracefully."""
    path = tmp_path / "missing.json"
    c = Contacts(contacts_file=path)
    assert len(c.list_ids()) == 0


def test_reload(sample_contacts, tmp_path):
    """reload() should pick up changes from disk."""
    c = Contacts(contacts_file=sample_contacts)
    assert c.is_valid("aaron") is True

    # Add a new contact
    data = json.loads(sample_contacts.read_text())
    data["contacts"].append({"id": "newperson", "name": "New Person", "email": "new@test.com"})
    sample_contacts.write_text(json.dumps(data))

    c.reload()
    assert c.is_valid("newperson") is True
