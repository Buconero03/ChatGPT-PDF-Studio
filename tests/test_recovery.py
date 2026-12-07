"""Local history index and SQLite schema migration tests; no provider API calls."""
import tempfile
import unittest
from pce.store import Store

class TestRecovery(unittest.TestCase):
    def setUp(self):
        self.folder=tempfile.TemporaryDirectory()
        self.store=Store(self.folder.name)
        self.messages=[{'message_key':f'assistant:m{i}', 'role':'assistant', 'content':f'Messaggio numero {i}'} for i in (4,5,6)]
        self.store.ingest({'project_id':'test-chatgpt','source':'chatgpt','conversation_id':'https://chatgpt.com/c/abc',
            'title':'Test cronologia','messages':self.messages})
    def tearDown(self):self.folder.cleanup()
    def test_recover_reverse_then_preserve_chronology(self):
        self.store.ingest({'project_id':'test-chatgpt','source':'chatgpt',
            'conversation_id':'https://chatgpt.com/c/abc','title':'Test cronologia',
            'messages':[{'message_key':f'assistant:m{i}', 'role':'assistant','content':f'Messaggio numero {i}'} for i in (1,2,3)]})
        r=self.store.record_recovery({'project_id':'test-chatgpt','source':'chatgpt','conversation_id':'https://chatgpt.com/c/abc',
            'keys':[f'assistant:m{i}' for i in range(1,7)],'steps':12,'observed_count':6,
            'outcome':'concluso','reached_top':True})
        self.assertEqual(r['matched'],6)
        data=self.store.project_data('test-chatgpt')
        self.assertEqual([m['message_key'] for m in data['messages']],[f'assistant:m{i}' for i in range(1,7)])
        self.assertEqual(data['recovery_runs'][0]['matched_count'],6)
        self.assertFalse(r['source_history_complete'])
        self.assertTrue(r['reached_top'])
        # A later incoming message without historical index should be last.
        self.store.ingest({'project_id':'test-chatgpt','source':'chatgpt','conversation_id':'https://chatgpt.com/c/abc',
            'messages':[{'message_key':'assistant:m7','role':'assistant','content':'Messaggio numero 7'}]})
        self.assertEqual([m['message_key'] for m in self.store.project_data('test-chatgpt')['messages']][-1],'assistant:m7')
    def test_invalid_or_cross_project_recovery(self):
        common={'project_id':'test-chatgpt','source':'chatgpt','conversation_id':'https://chatgpt.com/c/abc',
                'outcome':'concluso','steps':4,'keys':['assistant:m4']}
        for extra in ({'keys':['assistant:m4','assistant:m4']},{'steps':999},{'source':'unknown'},
                      {'project_id':'other'},{'outcome':'untrusted'}):
            with self.subTest(extra=extra),self.assertRaises(ValueError):
                self.store.record_recovery({**common,**extra})
    def test_migration_idempotent(self):
        s=Store(self.folder.name)
        self.assertEqual(len(s.project_data('test-chatgpt')['messages']),3)
        with s.connect() as db:
            columns={r[1] for r in db.execute('PRAGMA table_info(messages)')}
            self.assertIn('source_order',columns)

if __name__=='__main__':unittest.main()
