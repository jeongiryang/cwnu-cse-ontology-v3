import asyncio
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from ops.demo.journal_app import Journal, Ledger


class TrafficJournal(unittest.TestCase):
    def test_delivered_chunks_environment_and_private_session_keys(self):
        async def run(root):
            for role in ("public", "development"):
                ledger = Ledger(root / role, role, "measured")
                delivered = []

                async def application(scope, receive, send):
                    await receive()
                    await send({"type":"http.response.start","status":200,"headers":[(b"content-type",b"text/event-stream")]})
                    frames = [('conversation',{'id':'opaque-session-token'}),('progress',None),('delta',{'text':'130'}),
                              ('delta',{'text':'학점'}),('done',{'trace':{'loc':None,'audit_id':'sensitive','routes':['lookup']}})]
                    data = "".join("event: "+k+"\ndata: "+json.dumps(v,ensure_ascii=False)+"\n\n" for k,v in frames).encode()
                    await send({"type":"http.response.body","body":data[:103],"more_body":True})
                    await send({"type":"http.response.body","body":data[103:],"more_body":False})

                async def receive():
                    return {"type":"http.request","body":json.dumps({"question":"졸업학점은?","audit_id":"opaque-file"}).encode()}

                async def send(event):
                    delivered.append(event)

                await Journal(application,ledger)({"type":"http","path":"/api/chat","method":"POST"}, receive, send)
                identifier = dict(delivered[0]["headers"])[b"x-cwnu-request-id"].decode()
                with closing(sqlite3.connect(ledger.database)) as db:
                    row = db.execute("SELECT environment,build,question,answer,outcome,first_ms,complete_ms,"
                                     "received_utc,finished_utc,room_key,audit_key,trace_json FROM requests WHERE id=?",
                                     (identifier,)).fetchone()
                self.assertEqual(row[:5], (role,"measured","졸업학점은?","130학점","done"))
                self.assertLessEqual(row[5], row[6])
                self.assertTrue(row[7] and row[8])
                self.assertEqual(row[9:11],(ledger.key("opaque-session-token"),ledger.key("opaque-file")))
                self.assertNotIn("sensitive",row[11])
            self.assertNotEqual(Ledger(root/"public","public","next").key("same"),
                                Ledger(root/"development","development","next").key("same"))

        with TemporaryDirectory() as temp:
            asyncio.run(run(Path(temp)))


if __name__ == "__main__":
    unittest.main()
