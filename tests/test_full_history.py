"""Regression and safety tests for the full-history extension."""
import io
import json
import tempfile
import unittest
from pathlib import Path
import zipfile

from pce.store import Store
from pce.full_history import import_full_history,preview_export,_stream_json_array
from pce.full_analysis import analyze_all,_chunk_messages


def fixture(count=7,long=False):
    mp={};prev=None
    for i in range(count):
        uid=f'turn{i}';text=('test PASS V12; next steps\n' * 12000 if long and i==2 else f'Pass V{i}: test SUCCESS; prossimo passo release {i}')
        mp[uid]={'parent':prev,'message':{'id':f'm{i}','author':{'role':'user' if i%2==0 else 'assistant'},
            'content':{'content_type':'text','parts':[text]},'create_time':float(i)}}
        prev=uid
    return [{'id':'11111111-1111-4111-8111-111111111111','title':'Ripresa integrale LANG V3','mapping':mp,'current_node':prev}]


class FullHistoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.store=Store(self.root/'archive')
    def makezip(self,convs,file_name='conversations.json'):
        path=self.root/'export.zip'
        with zipfile.ZipFile(path,'w',compression=zipfile.ZIP_DEFLATED) as z:
            z.writestr(file_name,json.dumps(convs))
        return path
    def test_preview_then_full_import(self):
        path=self.makezip(fixture())
        p=preview_export(path,conversation_id='11111111-1111-4111-8111-111111111111')
        self.assertEqual(p['preview'][0]['messages_on_active_path'],7)
        r=import_full_history(self.store,path,'mylang_full',conversation_id='11111111-1111-4111-8111-111111111111')
        self.assertEqual(r['new_text_fragments'],7)
        self.assertEqual(len(self.store.project_data('mylang_full')['messages']),7)
        again=import_full_history(self.store,path,'mylang_full',conversation_id='11111111-1111-4111-8111-111111111111')
        self.assertEqual(again['new_text_fragments'],0)
        self.assertEqual(again['unchanged_fragments'],7)
    def test_filter_required(self):
        with self.assertRaisesRegex(ValueError,'Choose'):
            import_full_history(self.store,self.makezip(fixture()),'test')
    def test_long_messages_not_silently_truncated(self):
        path=self.makezip(fixture(4,True))
        result=import_full_history(self.store,path,'mylang_full',title_contains='LANG')
        data=self.store.project_data('mylang_full')
        self.assertGreater(result['text_fragments_examined'],4)
        large=''.join(m['content'] for m in data['messages'] if 'm2' in m['message_key'])
        expected=fixture(4,True)[0]['mapping']['turn2']['message']['content']['parts'][0]
        self.assertEqual(large,expected)
    def test_report_all_messages_and_pdf(self):
        path=self.makezip(fixture(18))
        import_full_history(self.store,path,'mylang_full',title_contains='LANG')
        res=analyze_all(self.store,'mylang_full')
        self.assertEqual(res['messages_analyzed'],18)
        self.assertTrue(Path(res['complete_analysis_and_transcript_pdf']).is_file())
        self.assertTrue(Path(res['analysis_pdf']).is_file())
        self.assertEqual(json.loads(Path(res['analysis_json']).read_text())['analysis']['message_count'],18)
    def test_does_not_send_network_without_model(self):
        path=self.makezip(fixture(3));import_full_history(self.store,path,'test',title_contains='LANG')
        # The no-model path never calls the local generation function.
        from unittest.mock import patch
        with patch('pce.full_analysis._local_generate',side_effect=AssertionError('Unexpected call')):
            analyze_all(self.store,'test',with_full_pdf=False)
    def test_local_model_chunk_cache_resume(self):
        from unittest.mock import patch
        from pce.full_analysis import _hierarchical_llm
        messages=[{'id':1,'content':'Un test completo PASS V30','source':'demo',
                   'role':'user','conversation_title':'demo'}]
        cache=self.root/'ai_cache'
        with patch('pce.full_analysis._local_generate',return_value='Verifica [MSG 1] V30: test PASS riportato') as mock:
            first,meta=_hierarchical_llm(messages,'demo-model',cache_dir=cache)
            self.assertEqual(mock.call_count,1)
            self.assertEqual(meta['cache_hits'],0)
        with patch('pce.full_analysis._local_generate',side_effect=AssertionError('Cache miss')):
            second,meta=_hierarchical_llm(messages,'demo-model',cache_dir=cache)
            self.assertEqual(meta['cache_hits'],1)
            self.assertEqual(second,first)

    def test_streamed_json_decoder(self):
        self.assertEqual(list(_stream_json_array(io.StringIO('[ {"x":1}, {"x":2} ]'))),[{'x':1},{'x':2}])
        with self.assertRaises(ValueError):list(_stream_json_array(io.StringIO('[{"x":1}')))
    def test_chunk_coverage(self):
        data=[{'id':i,'content':'abcdefghij'*500,'source':'chatgpt','role':'user','conversation_title':'x'} for i in range(8)]
        chunks=_chunk_messages(data,limit=2000)
        self.assertTrue(len(chunks)>8)
        for i in range(8):
            self.assertTrue(any(f'[MSG {i} |' in c for c in chunks))

if __name__=='__main__':unittest.main()
