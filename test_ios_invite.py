"""Test the invitation flow without importing the bot runtime or calling services."""
import ast
import hashlib
import re
import secrets
import unittest
from pathlib import Path
from unittest.mock import MagicMock


def invitation_scope():
    tree = ast.parse(Path(__file__).with_name("bot.py").read_text(encoding="utf-8"))
    funcs = {"get_ios_invite_keyboard", "handle_ios_invite", "change_ios_invite"}
    body = [node for node in tree.body
            if (isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id.startswith("IOS_INVITE_") for t in node.targets))
            or (isinstance(node, ast.FunctionDef) and node.name in funcs)]
    scope = dict(re=re, hashlib=hashlib, secrets=secrets, get_super_admin_keyboard=lambda: {},
                 get_cancel_keyboard=lambda: {}, send_message=MagicMock(), user_states=MagicMock(),
                 normalize_digits=lambda s: s.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")),
                 ios_invites_live=MagicMock(return_value=False), logger=MagicMock())
    exec(compile(ast.Module(body=body, type_ignores=[]), "bot.py", "exec"), scope)
    return scope


class IOSInvitesTest(unittest.TestCase):
    def test_group_and_non_superadmin_never_issue(self):
        s = invitation_scope()
        issue = s["change_ios_invite"] = MagicMock()
        for channel, actor in [("group", {"db_id": 1, "role": "super_admin"}),
                               ("private", {"db_id": 1, "role": "admin"})]:
            self.assertTrue(s["handle_ios_invite"](123, channel, "۱۲۳۴", "IOS_INVITE_ISSUE", actor))
        issue.assert_not_called()

    def test_preview_blocks_issue_but_allows_revocation(self):
        s = invitation_scope()
        update = s["change_ios_invite"] = MagicMock(return_value=("revoked", None))
        for state in ("IOS_INVITE_ISSUE", "IOS_INVITE_REVOKE"):
            s["handle_ios_invite"](123, "private", "۱۲۳۴", state, {"db_id": 9, "is_super_admin": True})
        update.assert_called_once_with(9, "1234", False)

    def test_only_hash_is_inserted_and_link_expires_in_three_months(self):
        s = invitation_scope()
        conn, cur = MagicMock(), MagicMock()
        cur.fetchone.side_effect = [(9,), (14,)]
        conn.cursor.return_value.__enter__.return_value = cur
        s.update(get_db_connection=lambda: conn, return_db_connection=MagicMock())
        status, link = s["change_ios_invite"](9, "1234", True)
        self.assertEqual(status, "issued")
        raw = link.split("#activate=", 1)[1]
        self.assertRegex(raw, r"^[A-Za-z0-9_-]{43}$")
        inserts = [(sql, args) for sql, args in (c.args for c in cur.execute.call_args_list if len(c.args) == 2)
                   if "INSERT INTO mellat_ios_web.tickets" in sql]
        self.assertEqual(len(inserts), 1)
        self.assertIn("interval '6 months'", inserts[0][0])
        self.assertEqual(inserts[0][1], (hashlib.sha256(raw.encode("ascii")).hexdigest(), "1234", 14, 9))
        s["return_db_connection"].assert_called_once_with(conn)

    def test_sql_layer_rechecks_superadmin(self):
        s = invitation_scope()
        conn, cur = MagicMock(), MagicMock()
        cur.fetchone.return_value = None
        conn.cursor.return_value.__enter__.return_value = cur
        s.update(get_db_connection=lambda: conn, return_db_connection=MagicMock())
        self.assertEqual(s["change_ios_invite"](9, "1234", True), ("forbidden", None))
        self.assertFalse(any("mellat_ios_web.tickets" in call.args[0] for call in cur.execute.call_args_list))


if __name__ == "__main__":
    unittest.main()
