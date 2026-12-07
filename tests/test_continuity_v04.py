"""v0.4 contract tests: mixed-chat isolation, prompt correctness, and download authorization."""
import json
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from unittest.mock import patch
from pce.store import Store
from pce.full_analysis import analyze_all
from pce.pdf_export import export_pdf
from pce.server import PceServer


def add(store, project, convo, title, lines):
    return store.ingest({'project_id':project,'source':'chatgpt',
        'conversation_id':convo,'title':title,'url':'https://chatgpt.com/c/'+convo,
        'messages':[{'message_key':'u'+str(i),'role':'user' if i%2==0 else 'assistant','content':line}
                  for i,line in enumerate(lines)]})


class ContinuityV04Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.store=Store(Path(self.tmp.name)/'data')
        add(self.store,'mixed','mylang-conversation','Ripresa integrale LANG V3',[
            'Obiettivo: creare il kernel MyLang con runtime personalizzato e VM V28.',
            'QUALIFICATION: MYLANG_V27_RSA_PSS_TLS13_HTTPS PASS in gcc e clang.',
            'Problema: requisito di supporto ECDSA ancora da implementare.',
            'Prossimo passo: integrare ECDSA nel TLS native. ...Show more'])
        add(self.store,'mixed','anime-conversation','Cerca anime 24 episodi',[
            'Voglio trovare anime bionda con spada. Nessuna informazione sul kernel.'])
        self.convs=self.store.list_conversations('mixed')
        self.mylang_id=next(c['conversation_db_id'] for c in self.convs if c['title'].startswith('Ripresa'))
        self.anime_id=next(c['conversation_db_id'] for c in self.convs if c['title'].startswith('Cerca'))

    def test_does_not_allow_implicit_mixed_export(self):
        with self.assertRaisesRegex(ValueError,'Select'):
            analyze_all(self.store,'mixed')
        with self.assertRaisesRegex(ValueError,'Select'):
            export_pdf(self.store,'mixed')

    def test_isolation_and_prompt_pipeline(self):
        data=self.store.project_data('mixed',self.mylang_id)
        self.assertEqual(len(data['conversations']),1)
        self.assertEqual(len(data['messages']),4)
        self.assertEqual(len(data['checkpoints']),0)
        output=analyze_all(self.store,'mixed',conversation_db_id=self.mylang_id)
        self.assertEqual(output['messages_analyzed'],4)
        self.assertFalse(output['semantic_summary'])
        for name in ('analysis_pdf','complete_analysis_and_transcript_pdf','technical_summary_pdf',
                     'technical_summary_md','continuity_prompt_txt','continuity_manifest_json','transcript_json'):
            self.assertTrue(Path(output[name]).is_file(),name)
        txt=Path(output['technical_summary_md']).read_text('utf-8')
        prompt=Path(output['continuity_prompt_txt']).read_text('utf-8')
        self.assertIn('V27',prompt)
        self.assertIn('ECDSA',prompt)
        self.assertIn('[MSG ',prompt)
        self.assertIn('NON certifica',prompt)
        self.assertIn('troncamento',prompt)
        self.assertIn('Sintesi semantica',txt)
        self.assertNotIn('anime bionda',prompt)
        self.assertNotIn('anime bionda',txt)
        archive=json.loads(Path(output['transcript_json']).read_text('utf-8'))
        self.assertEqual(len(archive['conversations']),1)
        self.assertEqual(len(archive['messages']),4)
        manifest=json.loads(Path(output['continuity_manifest_json']).read_text('utf-8'))
        self.assertEqual(manifest['conversation_db_id'],self.mylang_id)
        self.assertFalse(manifest['source_completeness_verified'])
        self.assertEqual(len(manifest['possible_truncation_message_ids']),1)
        anime=analyze_all(self.store,'mixed',conversation_db_id=self.anime_id,with_full_pdf=False)
        self.assertNotEqual(output['continuity_prompt_txt'],anime['continuity_prompt_txt'])
        self.assertIn('anime bionda',Path(anime['continuity_prompt_txt']).read_text('utf-8'))
        self.assertIsNone(anime['complete_analysis_and_transcript_pdf'])

    def test_export_pdf_scoped(self):
        result=export_pdf(self.store,'mixed',True,self.mylang_id)
        archive=json.loads(Path(result['archive_json']).read_text('utf-8'))
        self.assertEqual(len(archive['messages']),4)
        self.assertTrue(Path(result['pdf']).exists())

    def test_invalid_scope_does_not_leak(self):
        add(self.store,'private','private-conversation','Other private project',['Secret from other project'])
        foreign=self.store.list_conversations('private')[0]['conversation_db_id']
        with self.assertRaises(ValueError):self.store.project_data('mixed',foreign)
        with self.assertRaises(ValueError):analyze_all(self.store,'mixed',conversation_db_id=foreign)
        with self.assertRaises(ValueError):self.store.project_data('mixed',True)

    def test_local_ai_summary_is_marked_as_unverified(self):
        with patch('pce.full_analysis._hierarchical_llm',return_value=('Test PASS riportato [MSG 2]',
                   {'model':'fake-local','chunks':1,'messages_analyzed':4})):
            result=analyze_all(self.store,'mixed',model='fake-local',conversation_db_id=self.mylang_id,with_full_pdf=False)
        self.assertTrue(result['semantic_summary'])
        self.assertIn('Test PASS riportato',Path(result['continuity_prompt_txt']).read_text('utf-8'))
        self.assertIn('da verificare',Path(result['technical_summary_md']).read_text('utf-8'))

    def test_authenticated_conversation_endpoint(self):
        server=PceServer(('127.0.0.1',0),self.store,idle_seconds=600)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
        def call(path,method='GET',payload=None,auth=True):
            headers={'Host':'127.0.0.1:'+str(server.server_port)}
            if auth:headers['X-PCE-Token']=server.secret
            if payload is not None:headers['Content-Type']='application/json'
            request=Request(f'http://127.0.0.1:{server.server_port}'+path,
                data=json.dumps(payload).encode('utf-8') if payload is not None else None,
                headers=headers,method=method)
            return urlopen(request,timeout=10)
        with self.assertRaises(HTTPError) as err:call('/api/conversations?project_id=mixed',auth=False)
        self.assertEqual(err.exception.code,401)
        with call('/api/conversations?project_id=mixed') as r:
            self.assertEqual(len(json.load(r)['conversations']),2)
        with self.assertRaises(HTTPError) as err:
            call('/api/analyze','POST',{'project_id':'mixed'})
        self.assertEqual(err.exception.code,400)
        with call('/api/analyze','POST',{'project_id':'mixed','conversation_db_id':self.mylang_id,
                                      'with_transcript_pdf':False}) as r:
            self.assertEqual(json.load(r)['messages_analyzed'],4)
        path=f'/api/download?project_id=mixed&conversation_db_id={self.mylang_id}&file=Continuity_Prompt.txt'
        with call(path) as r:self.assertIn('V27',r.read().decode('utf-8'))
        with self.assertRaises(HTTPError) as err:
            call('/api/download?project_id=private&conversation_db_id='+str(self.mylang_id)+'&file=Continuity_Prompt.txt')
        self.assertEqual(err.exception.code,400)


if __name__=='__main__':unittest.main()
