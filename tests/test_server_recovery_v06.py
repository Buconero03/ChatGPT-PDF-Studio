import tempfile
import unittest
from pathlib import Path
from pce.store import Store

class RecoveryV06Tests(unittest.TestCase):
    def test_new_outcome_without_claim_of_original_completeness(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=Store(tmp)
            store.ingest({"project_id":"qa","source":"chatgpt","conversation_id":"https://chatgpt.com/c/abc",
                          "title":"QA","messages":[{"message_key":"user:1","role":"user","content":"first message"}]})
            data=store.record_recovery({"project_id":"qa","source":"chatgpt","conversation_id":"https://chatgpt.com/c/abc",
                    "keys":["user:1"],"steps":12,"outcome":"viewport_esplorato","reached_top":True,"observed_count":1})
            self.assertTrue(data["reached_top"])
            self.assertFalse(data["source_history_complete"])
            data=store.record_recovery({"project_id":"qa","source":"chatgpt","conversation_id":"https://chatgpt.com/c/abc",
                    "keys":["user:1"],"steps":12,"outcome":"parziale","reached_top":True,"observed_count":1})
            self.assertFalse(data["reached_top"])
            self.assertFalse(data["source_history_complete"])
