"""Tests for log sanitization."""

from __future__ import annotations

from proxmox.sanitize import sanitize_for_log, sanitize_preview


class TestSanitizeForLog:
    def test_password_redacted(self):
        result = sanitize_for_log({"username": "root", "password": "secret123"})
        assert result["username"] == "root"
        assert result["password"] == "<redacted>"

    def test_ticket_redacted(self):
        result = sanitize_for_log({"ticket": "PVE:root@pam:AAAA::long-value"})
        assert result["ticket"] == "<redacted>"

    def test_csrf_redacted(self):
        result = sanitize_for_log({"CSRFPreventionToken": "abc123"})
        assert result["CSRFPreventionToken"] == "<redacted>"

    def test_nested_redaction(self):
        result = sanitize_for_log({"data": {"password": "secret", "name": "vm1"}})
        assert result["data"]["password"] == "<redacted>"
        assert result["data"]["name"] == "vm1"

    def test_pve_ticket_value_redacted(self):
        result = sanitize_for_log("PVE:root@pam:AAAA::a-long-ticket-value")
        assert result == "<redacted PVE ticket>"

    def test_list_truncation(self):
        big_list = list(range(100))
        result = sanitize_for_log(big_list, max_list=5)
        assert len(result) == 6  # 5 items + truncation message
        assert "more items" in result[-1]

    def test_primitives_pass_through(self):
        assert sanitize_for_log(42) == 42
        assert sanitize_for_log(True) is True
        assert sanitize_for_log(None) is None


class TestSanitizePreview:
    def test_returns_string(self):
        result = sanitize_preview({"key": "value"})
        assert isinstance(result, str)
        assert "key" in result
