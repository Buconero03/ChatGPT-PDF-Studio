import tempfile
import unittest
from pathlib import Path
from pce.store import Store
from pce.full_analysis import analyze_all
from pce.quality_summary import extract_digest

class EvidenceDigestTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store=Store(Path(self.temp.name)/'data')
        self.store.ingest({'project_id':'mylang','source':'chatgpt','conversation_id':'https://chatgpt.com/c/abc',
          'title':'MyLang','messages':[
            {'message_key':'u1','role':'user','content':'QUALIFICATION: MYLANG_V25_RSA_PSS_X509 PASS\nPROMOTED: 9 files\necho "ERRORE: ZIP V25 non trovato su F:"'},
            {'message_key':'a2','role':'assistant','content':'MyLang V25 RSA-PSS X.509 verifiche; prossimo passo integrare TLS 1.3.'},
            {'message_key':'u3','role':'user','content':'QUALIFICATION: MYLANG_V26_RSA_TRUST PASS\nPROMOTED: 7 files'},
            {'message_key':'a4','role':'assistant','content':'MyLang V26 verifica catene. Rimane da estendere a ECDSA.'}
          ]})
    def test_source_based_digest(self):
        data=self.store.project_data('mylang')
        d=extract_digest(data)
        self.assertIn('V25',d['releases'])
        self.assertIn('V26',d['releases'])
        self.assertEqual(len(d['failures']),0,'shell echo guard is not runtime error')
        self.assertTrue(d['releases']['V25']['promotions'])
        self.assertEqual(len(d['releases']['V25']['tests']),1)
    def test_report_and_prompt_are_meaningful(self):
        output=analyze_all(self.store,'mylang')
        summary=Path(output['technical_summary_md']).read_text('utf-8')
        prompt=Path(output['continuity_prompt_txt']).read_text('utf-8')
        for text in [summary,prompt]:
            self.assertIn('Evoluzione tecnica ricostruita',text)
            self.assertIn('V25',text)
            self.assertIn('V26',text)
            self.assertIn('[MSG ',text)
            self.assertNotIn('## Errori osservati nel testo (non script di controllo)\n\n- [MSG 1',text)
        self.assertFalse(output['source_completeness_verified'])

if __name__=='__main__':unittest.main()
