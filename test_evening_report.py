import ast
import os
from datetime import timedelta
from pathlib import Path
from unittest import TestCase
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

import jdatetime
from apscheduler.triggers.cron import CronTrigger

from evening_report import format_report, insights, select_headlines, top_five


M = 1_000_000
TODAY = "1405/10/08"
TREE = ast.parse(Path(__file__).with_name('bot.py').read_text())


def load_handlers():
    # Isolate scheduled jobs from the live bot, database, and messaging credentials.
    names = {"_working_dates", "_shamsi_string", "_shamsi_date_obj", "add_days_to_shamsi",
             "get_shamsi_date_formatted", "escape_markdown", "build_evening_report",
             "send_end_of_day_to_group", "send_daily_report_to_admins",
             "send_scheduled_report_to_group", "start_scheduler"}
    nodes = [n for n in TREE.body if isinstance(n, ast.FunctionDef) and n.name in names]
    ctx = dict(globals(), get_bot_status=lambda: True, get_auto_report_status=lambda: True,
               get_shamsi_date=lambda: TODAY, get_all_admins=lambda: [(1, 10), (2, 20)],
               get_db_connection=MagicMock(), return_db_connection=MagicMock(),
               send_message=MagicMock(return_value={"ok": True}), logger=MagicMock(),
               get_http_session=MagicMock(), group_report_settings=lambda: {"all": True, "end_of_day": True},
               BASE_URL="https://test.invalid", IRAN_TZ=ZoneInfo("Asia/Tehran"))
    import re
    ctx['re'] = re
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "bot.py", "exec"), ctx)
    return ctx


def headline_map(values):
    days = list(values)
    names = {k: str(k) for amounts in values.values() for k in amounts}
    return {kind: text for kind, _, text in insights(names, days, values, {days[-1]: {}})}


class EveningReport(TestCase):
    def test_zero_vs_missing(self):
        rows = [(1,"الف",TODAY,0,0,0),(2,"ب",None,None,None,None),
                (3,"ج",TODAY,M,2*M,3*M)]
        msg = format_report(TODAY, TODAY, [TODAY], rows, str)
        for phrase in ("۲ از ۳ شعبه", "۶۷٪", "▫️ ب", "🥇 ج: ۳", "*خلاصه عملکرد*", "🔔 *یادآوری:*"):
            self.assertIn(phrase, msg)
        for phrase in ("▫️ الف", "هدف", "**", "تحلیل مدیریتی", "رکورد", "رشد", "🥈"):
            self.assertNotIn(phrase, msg)

    def test_all_registered_zero_and_none(self):
        for d in (TODAY, None):
            msg = format_report(TODAY, TODAY, [TODAY], [(1, "الف", d, 0, 0, 0)], str)
            self.assertEqual("۱۰۰٪" in msg, d is not None)
            self.assertEqual("یادآوری" in msg, d is None)
            self.assertNotIn("🏆", msg)
            self.assertNotIn("رکورد", msg)

    def test_average_includes_zero_excludes_missing_and_today(self):
        days = {f"1405/10/0{i}": v for i,v in enumerate(
            [{1:0},{1:10},{2:1},{1:20},{1:15}],1)}
        self.assertIn("50٪", headline_map(days)["growth"])
        days["1405/10/01"] = {}
        self.assertNotIn("growth", headline_map(days))

    def test_no_artificial_winner(self):
        self.assertEqual(top_five(dict(enumerate([60,50,40,30,20,20,0]))), list(range(6)))
        self.assertNotIn("leader", headline_map({"1405/10/01":{1:20,2:20}, TODAY:{1:20,2:20}}))

    def test_new_month_and_zero_baseline(self):
        data = {"1405/09/30":{1:200},"1405/10/01":{1:100}}
        self.assertEqual(set(headline_map(data)), {"previous"})
        data["1405/09/30"] = {1:0}
        self.assertEqual(headline_map(data), {})

    def test_selection_limits_and_repeat_priority(self):
        items = [(str(k),frozenset([k]),str(k)) for k in range(7)]
        items.insert(1, ("other",frozenset([0]),"same branch"))
        picked = select_headlines(items, [items[2]])
        self.assertEqual([t for _,_,t in picked], ["0","2","3","4","5"])

    def test_trends_records_and_leader(self):
        data = {f"1405/10/0{i}": {1:7, 2:v} for i,v in enumerate([1,2,3,40],1)}
        metrics = headline_map(data)
        self.assertTrue({"new_leader","record","personal","growth","climb","average","above",
                         "rising","firsts","month","previous"}.issubset(metrics))
        self.assertNotIn("run", headline_map({"1405/10/01":{1:1},"1405/10/02":{},TODAY:{1:4}}))

    def test_return_and_streak(self):
        data = {f"1405/10/0{i}": {j: (9 if j==6 and i in (1,5) else 7-j)
                                    for j in range(1,7)} for i in range(1,6)}
        self.assertIn("return", headline_map(data))
        self.assertIn("run", headline_map({d:{1:1} for d in data}))

    @patch.dict(os.environ, REPORTS_GROUP_CHAT_ID="-42")
    def test_routes_and_controls(self):
        ctx=load_handlers()
        cur=ctx["get_db_connection"]().cursor().__enter__()
        cur.fetchall.side_effect=[[], [(1,"الف_ب",TODAY,M,0,M)]]*4
        reply=ctx["get_http_session"]().get.return_value
        reply.json.return_value={"ok":True,"result":{"id":-42,"type":"group","title":"کارگروه تخصصی وصول مطالبات"}}
        ctx["send_end_of_day_to_group"]()
        ctx["send_daily_report_to_admins"]()
        calls=ctx["send_message"].call_args_list
        self.assertEqual([c.args[0] for c in calls], [-42,10,20])
        self.assertEqual(len({c.args[1] for c in calls}), 1)
        self.assertIn(r"الف\_ب", calls[0].args[1])
        self.assertTrue(all(c.args[0].strip().startswith("SELECT") for c in cur.execute.call_args_list))
        ctx["group_report_settings"]=lambda: {"all":True, "end_of_day":False}
        ctx["get_auto_report_status"]=lambda: False
        ctx["send_end_of_day_to_group"]()
        ctx["send_daily_report_to_admins"]()
        self.assertEqual(ctx["send_message"].call_count,3)

    def test_working_calendar(self):
        ctx=load_handlers()
        cur=ctx["get_db_connection"]().cursor().__enter__()
        cur.fetchall.side_effect=[[(TODAY,)],[]]
        self.assertIsNone(ctx["build_evening_report"](TODAY))
        friday=next(f"1405/10/0{i}" for i in range(1,8) if jdatetime.date(1405,10,i).togregorian().weekday()==4)
        self.assertIsNone(ctx["build_evening_report"](friday))

    def test_real_cron_triggers(self):
        ctx=load_handlers()
        fn=next(n for n in TREE.body if isinstance(n,ast.FunctionDef) and n.name=="start_scheduler")
        for node in ast.walk(fn):
            if isinstance(node,ast.Name) and node.id not in ctx:
                ctx[node.id]=MagicMock()
        ctx["start_scheduler"]()
        jobs={c.kwargs['id']:c.args[1] for c in ctx["BackgroundScheduler"]().add_job.call_args_list if len(c.args)>1}
        for key in ("group_end_of_day","daily_report_job"):
            self.assertEqual(str(jobs[key].timezone),"Asia/Tehran")
            self.assertEqual(str(jobs[key]), "cron[hour='20', minute='0']")
        self.assertEqual(str(jobs["group_unreported"]), "cron[hour='18', minute='30']")
        self.assertEqual(str(jobs["group_tomorrow_incoming"]), "cron[hour='8', minute='30']")
