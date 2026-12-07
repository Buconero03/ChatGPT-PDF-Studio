import json
from pathlib import Path
import tempfile
import unittest
from pce.store import Store
from pce.handoff import digest,verification,write_text_exports
from pce.pdf_export import export_pdf
from pce.tools import jsonrpc


class TestCore(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.store=Store(self.temp.name)
        self.payload={'project_id':'mylang','source':'demo','conversation_id':'c1','title':'Compiler','url':'https://example.invalid/chat',
            'messages':[{'message_key':'a','role':'user','content':'Sviluppiamo la versione V0.72.1'},
                        {'message_key':'b','role':'assistant','content':'TEST: PASS. TODO: aggiungere runtime e verificare regressioni.'}]}

    def tearDown(self):self.temp.cleanup()

    def test_ingest_dedup_revision_and_search(self):
        x=self.store.ingest(self.payload)
        self.assertEqual(x['inserted'],2)
        y=self.store.ingest(self.payload)
        self.assertEqual(y['unchanged'],2)
        self.payload['messages'][1]['content']='TEST: FAIL (negative fixture)'
        z=self.store.ingest(self.payload)
        self.assertEqual(z['updated'],1)
        data=self.store.project_data('mylang')
        self.assertEqual(len(data['messages']),2)
        self.assertEqual(len(data['message_revisions']),1)
        self.assertEqual(len(self.store.search('mylang','FAIL')),1)
        self.assertEqual(len(self.store.search('mylang','PASS')),0)
        self.assertEqual(verification(data)['source_completeness_verified'],False)

    def test_export_summary_and_full(self):
        self.store.ingest(self.payload)
        self.store.add_checkpoint('mylang','Milestone','Versione V0.72.1 testata. Prossimo passo: protocollo.',origin='manual')
        out=export_pdf(self.store,'mylang')
        file=Path(out['pdf'])
        self.assertTrue(file.read_bytes().startswith(b'%PDF-'))
        self.assertTrue(file.stat().st_size>1500)
        out2=export_pdf(self.store,'mylang',True)
        self.assertTrue(Path(out2['pdf']).stat().st_size>1500)
        archive=json.loads(Path(out['archive_json']).read_text(encoding='utf-8'))
        self.assertEqual(len(archive['messages']),2)
        self.assertIn('Milestone',Path(out['state_md']).read_text(encoding='utf-8'))

    def test_reject_bad_project_and_message(self):
        self.payload['project_id']='../evil'
        with self.assertRaises(ValueError):self.store.ingest(self.payload)
        self.payload['project_id']='mylang'
        self.payload['messages'][0]['role']='invalid'
        with self.assertRaises(ValueError):self.store.ingest(self.payload)
        # Invalid batch is rolled back completely.
        self.assertEqual(len(self.store.list_projects()[0:1]),1)
        self.assertEqual(len(self.store.project_data('mylang')['messages']),0)

    def test_mcp_protocol(self):
        self.store.ingest(self.payload)
        hello=jsonrpc(self.store,{'jsonrpc':'2.0','id':1,'method':'initialize','params':{'protocolVersion':'2025-11-25'}})
        self.assertEqual(hello['result']['protocolVersion'],'2025-11-25')
        tools=jsonrpc(self.store,{'jsonrpc':'2.0','id':2,'method':'tools/list'})
        self.assertGreaterEqual(len(tools['result']['tools']),6)
        result=jsonrpc(self.store,{'jsonrpc':'2.0','id':3,'method':'tools/call','params':{'name':'get_project_state','arguments':{'project_id':'mylang'}}})
        self.assertEqual(json.loads(result['result']['content'][0]['text'])['message_count'],2)
        self.assertIsNone(jsonrpc(self.store,{'jsonrpc':'2.0','method':'notifications/initialized'}))
