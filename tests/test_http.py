import json
import tempfile
import threading
import unittest
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from pce.store import Store
from pce.server import PceServer

class TestHttp(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.store=Store(self.tmp.name)
        self.server=PceServer(('127.0.0.1',0),self.store,600)
        self.base='http://127.0.0.1:'+str(self.server.server_port)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join(2);self.tmp.cleanup()

    def post(self,path,payload,token=None,origin=None):
        hdr={'Content-Type':'application/json','X-PCE-Token':token or self.store.token()}
        if origin:hdr['Origin']=origin
        request=Request(self.base+path,data=json.dumps(payload).encode('utf-8'),headers=hdr)
        with urlopen(request,timeout=10) as r:return json.load(r)

    def test_health_and_ingest_and_mcp(self):
        with urlopen(self.base+'/health') as r:self.assertEqual(json.load(r)['status'],'ok')
        obj={'project_id':'backend','source':'chatgpt','conversation_id':'conversation',
            'messages':[{'message_key':'user-1','role':'user','content':'PASS qualifica runtime'}]}
        self.assertEqual(self.post('/api/ingest',obj)['inserted'],1)
        reply=self.post('/mcp',{'jsonrpc':'2.0','id':7,'method':'tools/list'})
        self.assertGreater(len(reply['result']['tools']),5)
        state=self.post('/api/verify',{'project_id':'backend'})
        self.assertEqual(state['stored_messages'],1)
        self.assertFalse(state['source_completeness_verified'])
        self.assertTrue(self.post('/api/export',{'project_id':'backend'})['pdf'].endswith('.pdf'))

    def test_security_blocks_invalid_secret_and_origin(self):
        with self.assertRaises(HTTPError) as err:
            self.post('/api/verify',{'project_id':'default'},token='invalid')
        self.assertEqual(err.exception.code,401)
        with self.assertRaises(HTTPError) as err:
            self.post('/api/verify',{'project_id':'default'},origin='https://attacker.example')
        self.assertEqual(err.exception.code,403)

