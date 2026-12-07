import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from pce.store import Store
from pce.importers import import_chatgpt_export

class TestImporter(unittest.TestCase):
    def test_import_zip_filter_and_dedup(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'export.zip'
            conversations=[{'id':'unique-abc','title':'MyLang compiler','mapping':{
                'a':{'message':{'id':'m1','author':{'role':'user'},'create_time':1,'content':{'parts':['Ciao, versione V0.1']}}},
                'b':{'message':{'id':'m2','author':{'role':'assistant'},'create_time':2,'content':{'parts':['PASS tutti i test']}}}}},
                {'id':'other','title':'Personal','mapping':{'a':{'message':{'id':'m3','author':{'role':'user'},'content':{'parts':['secret unrelated']}}}}}]
            with zipfile.ZipFile(path,'w') as z:z.writestr('archive/conversations.json',json.dumps(conversations))
            store=Store(Path(tmp)/'db')
            result=import_chatgpt_export(store,path,'mylang','MyLang')
            self.assertEqual(result['new_messages'],2)
            self.assertEqual(len(store.project_data('mylang')['messages']),2)
            result2=import_chatgpt_export(store,path,'mylang','MyLang')
            self.assertEqual(result2['new_messages'],0)
