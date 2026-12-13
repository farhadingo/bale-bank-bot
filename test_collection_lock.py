import ast
from pathlib import Path
from unittest import TestCase
from unittest.mock import MagicMock


def setup(fetched):
    tree=ast.parse(Path(__file__).with_name("bot.py").read_text())
    term=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=="save_or_update_collection_with_note")
    cursor=MagicMock()
    cursor.fetchone.side_effect=fetched
    connection=MagicMock()
    connection.cursor.return_value.__enter__.return_value=cursor
    scope=dict(get_iran_time=lambda:object(),get_shamsi_date=lambda:"1405/09/22",MAX_AMOUNT_MILLIONS=10_000,
               get_db_connection=lambda:connection,return_db_connection=MagicMock(),
               can_edit_collection=lambda _:True,logger=MagicMock())
    exec(compile(ast.Module(body=[term],type_ignores=[]),"bot.py","exec"),scope)
    return scope[term.name],cursor,connection


class CollectionWriteGuards(TestCase):
    def test_moved_deputy_does_not_reach_collection_write(self):
        save,cur,db=setup([(22,)])
        self.assertEqual(save(11,2,4,"1405/09/22",5), (False,None))
        self.assertIn("FOR SHARE",cur.execute.call_args.args[0])
        db.commit.assert_not_called()

    def test_stale_edit_carries_original_timestamp_and_does_not_delete_score(self):
        save,cur,db=setup([(11,),None,("creation",),None])
        self.assertEqual(save(11,2,4,"1405/09/22",5,update_existing=True,expected_version="seen"),(False,None))
        sql,args=cur.execute.call_args.args
        self.assertIn("AND updated_at = %s",sql)
        self.assertEqual(args[-1],"seen")
        self.assertFalse(any("DELETE FROM scores" in call.args[0] for call in cur.execute.call_args_list))
        db.commit.assert_not_called()

    def test_unversioned_edit_and_old_day_not_written(self):
        save,cur,db=setup([])
        self.assertEqual(save(11,2,4,"1405/09/22",5,update_existing=True),(False,None))
        self.assertEqual(save(11,2,4,"1405/09/21",5),(False,None))
        cur.execute.assert_not_called()
