"""Exercise the bot menu and transport without contacting Bale or Supabase."""
import ast
import hashlib
import re
import secrets
import unittest
from pathlib import Path
from unittest.mock import MagicMock


def scope():
    tree = ast.parse(Path(__file__).with_name("bot.py").read_text(encoding="utf-8"))
    body = [node for node in tree.body
            if (isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id.startswith("WEB_CODE_")
                                                    for t in node.targets))
            or (isinstance(node, ast.FunctionDef) and node.name in
                {"get_web_code_keyboard", "change_web_code", "handle_web_code"})]
    env = dict(re=re, hashlib=hashlib, secrets=secrets, IOS_INVITE_ORIGIN="https://mellat-iphone.onrender.com/",
               LOGIN_BLACKLIST_ERROR="blocked", user_states=MagicMock(), send_message=MagicMock(),
               normalize_digits=lambda x: x.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")),
               get_cancel_keyboard=lambda: {}, get_super_admin_keyboard=lambda: {}, logger=MagicMock(),
               requests=MagicMock(), return_db_connection=MagicMock())
    exec(compile(ast.Module(body=body, type_ignores=[]), "bot.py", "exec"), env)
    return env


class WebCodeTest(unittest.TestCase):
    def test_only_superadmin_private_chat_can_issue(self):
        s = scope()
        issue = s["change_web_code"] = MagicMock(return_value=("issued", "123456"))
        actor = {"db_id": 9, "role": "super_admin"}
        for chat_type, user in (("group", actor), ("private", {"db_id": 9, "role": "admin"})):
            self.assertTrue(s["handle_web_code"](123, chat_type, "۱۲۳۴", "WEB_CODE_ISSUE", user))
        issue.assert_not_called()
        s["send_message"].reset_mock()
        self.assertTrue(s["handle_web_code"](123, "private", "۱۲۳۴", "WEB_CODE_ISSUE", actor))
        issue.assert_called_once_with(9, 123, "1234", True)
        self.assertIn("123456", s["send_message"].call_args.args[1])
        self.assertIn(s["IOS_INVITE_ORIGIN"], s["send_message"].call_args.args[1])

    def test_only_digest_stored_and_ticket_only_passed_to_edge(self):
        s = scope()
        conn, cur = MagicMock(), MagicMock()
        conn.cursor.return_value.__enter__.return_value = cur
        s["get_db_connection"] = lambda: conn
        cur.rowcount = 1
        reply = s["requests"].post.return_value
        reply.status_code = 200
        reply.json.return_value = {"url": s["IOS_INVITE_ORIGIN"], "code": "023456"}
        self.assertEqual(s["change_web_code"](7, 903, "1234", True), ("issued", "023456"))
        raw = s["requests"].post.call_args.kwargs["json"]["ticket"]
        self.assertFalse(s["requests"].post.call_args.kwargs["allow_redirects"])
        query, arguments = cur.execute.call_args.args
        self.assertIn("AND u.telegram_id=%s", query)
        self.assertEqual(arguments, (hashlib.sha256(raw.encode("ascii")).hexdigest(), "1234", "issue", 7, 903))
        cur.rowcount = 0
        s["requests"].reset_mock()
        self.assertEqual(s["change_web_code"](7, 904, "1234", True), ("forbidden", None))
        s["requests"].post.assert_not_called()


if __name__ == "__main__":
    unittest.main()
