"""Bounded, short-lived conversation state for the chat endpoint."""
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
from secrets import token_urlsafe
import sqlite3
from threading import Lock
from time import monotonic, time

MAX_TURNS = 12
MAX_BYTES = 16 * 1024
RECENT_TURNS = 4
MODEL_HISTORY_BYTES = 4096


def encoded(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf8")


def excerpt(text, size):
    data=text.encode("utf8")
    return text if len(data)<=size else data[:size-3].decode("utf8","ignore")+"…"


def model_history(turns):
    """Prefer the newest exchanges and bound the actual serialized history."""
    result=[]
    for turn in reversed(turns[-RECENT_TURNS:]):
        brief={"n":turn["n"],"질문":turn["q"],"답변":turn["a"]}
        if turn.get("resolved") and turn["resolved"]!=turn["q"]:brief["조회대상"]=turn["resolved"]
        if turn.get("pending"):brief["확인중"]=turn["pending"]
        if len(encoded([brief,*result]))>MODEL_HISTORY_BYTES:break
        result.insert(0,brief)
    return result


class RoomProblem(Exception):
    def __init__(self,status,code,message):
        super().__init__(message)
        self.status=status
        self.detail={"code":code,"message":message}


@dataclass(frozen=True)
class RoomTurn:
    room:str
    lease:str
    count:int
    size:int
    turns:list


@dataclass(frozen=True)
class DepartmentTurn:
    room:str
    lease:str
    pending:dict | None


class ChatRooms:
    def __init__(self, runtime_dir=None, lifetime=1800, capacity=256):
        path=":memory:"
        if runtime_dir:
            directory=Path(runtime_dir)
            directory.mkdir(mode=0o700,parents=True,exist_ok=True)
            path=directory/"chat-rooms-v1.sqlite"
        self.db=sqlite3.connect(path,check_same_thread=False)
        self.db.execute("PRAGMA secure_delete=ON")
        self.db.execute("""CREATE TABLE IF NOT EXISTS rooms (
            id TEXT PRIMARY KEY, binding TEXT, expires REAL, lease TEXT, lease_until REAL,
            count INTEGER NOT NULL, size INTEGER NOT NULL, history TEXT NOT NULL)""")
        self.db.execute("""CREATE TABLE IF NOT EXISTS department_confirmations (
            room TEXT PRIMARY KEY, question TEXT NOT NULL, candidates TEXT NOT NULL,
            lease TEXT NOT NULL, lease_until REAL NOT NULL, expires REAL NOT NULL)""")
        self.lock=Lock()
        self.lifetime=lifetime
        self.capacity=capacity

    @contextmanager
    def transaction(self):
        with self.lock,self.db:
            self.db.execute("BEGIN IMMEDIATE")
            yield self.db

    def begin(self,room,question,audit_id=None):
        now=monotonic()
        binding=sha256(audit_id.encode()).hexdigest() if audit_id else ""
        with self.transaction() as db:
            db.execute("DELETE FROM rooms WHERE expires<=?",(now,))
            if room is None:
                if db.execute("SELECT count(*) FROM rooms").fetchone()[0]>=self.capacity:
                    oldest=db.execute("SELECT id FROM rooms WHERE lease_until<=? ORDER BY expires LIMIT 1",(now,)).fetchone()
                    if not oldest:raise RoomProblem(503,"busy","잠시 후 다시 질문해 주세요.")
                    db.execute("DELETE FROM rooms WHERE id=?",oldest)
                room=token_urlsafe(32)
                db.execute("INSERT INTO rooms VALUES(?,?,?,'',0,0,0,'[]')",(room,binding,now+self.lifetime))
            state=db.execute("SELECT binding,lease_until,count,size,history FROM rooms WHERE id=?",(room,)).fetchone()
            if not state:
                raise RoomProblem(410,"room_expired","대화가 만료됐습니다. 새 대화를 시작해 주세요.")
            old_binding,leased,count,size,history=state
            if old_binding!=binding:
                raise RoomProblem(409,"attachment_changed","판정 파일이 바뀌었습니다. 새 대화에서 질문해 주세요.")
            if leased>now:raise RoomProblem(409,"turn_busy","이 대화의 앞선 답변이 끝난 뒤 질문해 주세요.")
            if count>=MAX_TURNS or size+len(question.encode())>=MAX_BYTES:
                raise RoomProblem(409,"room_limit","대화 길이 한도에 도달했습니다. 새 대화에서 이어서 질문해 주세요.")
            lease=token_urlsafe(18)
            db.execute("UPDATE rooms SET lease=?,lease_until=?,expires=? WHERE id=?",(lease,now+60,now+self.lifetime,room))
        return RoomTurn(room,lease,count,size,json.loads(history))

    def finish(self,ticket,question,answer,trace):
        context=trace.get("conversation") or {}
        entry={"n":ticket.count+1,"q":excerpt(question,680),"a":excerpt(answer,850),
               "resolved":excerpt(context.get("lookup") or question,680),
               "anchor":excerpt(trace.get("followup_anchor") or "",320)}
        entry["evidence"]=[r["id"] for r in trace.get("evidence",[]) if isinstance(r,dict) and r.get("id")][:14]
        entry["pages"]=sorted({r["page"] for r in trace.get("evidence",[]) if isinstance(r,dict) and isinstance(r.get("page"),int)})[:16]
        entry["document"]=trace.get("document","excerpt")
        entry["subjects"]=context.get("subjects") or (trace.get("intent") or {}).get("subjects",[])
        if context.get("missing"):entry["pending"]=context["missing"]
        if trace.get("catalogue_focus"):entry["catalogue_focus"]=trace["catalogue_focus"][:12]
        if context.get("audit_scope"):entry["audit_scope"]=context["audit_scope"]
        turns=list(ticket.turns)
        if context.get("reset"):turns=[]
        if context.get("remember",True):turns.append(entry)
        count=ticket.count+1
        size=ticket.size+len(question.encode())+len(answer.encode())
        with self.transaction() as db:
            changed=db.execute("""UPDATE rooms SET count=?,size=?,history=?,lease='',lease_until=0,expires=?
                                  WHERE id=? AND lease=?""",
                               (count,size,encoded(turns[-RECENT_TURNS:]).decode(),monotonic()+self.lifetime,ticket.room,ticket.lease)).rowcount
            if not changed:raise RuntimeError("Conversation turn lease expired")
        return {"turns":count,"can_continue":count<MAX_TURNS and size<MAX_BYTES,"turn_limit":MAX_TURNS}

    def release(self,ticket):
        with self.transaction() as db:
            db.execute("UPDATE rooms SET lease='',lease_until=0 WHERE id=? AND lease=?",(ticket.room,ticket.lease))

    def begin_department(self,room):
        room=room or token_urlsafe(32)
        now=time()
        lease=token_urlsafe(18)
        with self.transaction() as db:
            db.execute("DELETE FROM department_confirmations WHERE expires<=?",(now,))
            row=db.execute("SELECT question,candidates,lease_until FROM department_confirmations WHERE room=?",(room,)).fetchone()
            if row and row[2]>now:
                raise RoomProblem(409,"turn_busy","이 대화의 앞선 답변이 끝난 뒤 질문해 주세요.")
            if row:
                db.execute("UPDATE department_confirmations SET lease=?,lease_until=?,expires=? WHERE room=?",
                           (lease,now+60,now+self.lifetime,room))
            else:
                count=db.execute("SELECT count(*) FROM department_confirmations").fetchone()[0]
                if count>=self.capacity:
                    oldest=db.execute("SELECT room FROM department_confirmations WHERE lease_until<=? ORDER BY expires LIMIT 1",(now,)).fetchone()
                    if not oldest:raise RoomProblem(503,"busy","잠시 후 다시 질문해 주세요.")
                    db.execute("DELETE FROM department_confirmations WHERE room=?",oldest)
                db.execute("INSERT INTO department_confirmations VALUES(?,'','[]',?,?,?)",(room,lease,now+60,now+self.lifetime))
        return DepartmentTurn(room,lease,{"question":row[0],"ids":json.loads(row[1])} if row and row[0] else None)

    def finish_department(self,ticket,pending=None):
        with self.transaction() as db:
            if pending:
                db.execute("""UPDATE department_confirmations SET question=?,candidates=?,lease='',lease_until=0,expires=?
                              WHERE room=? AND lease=?""",(pending["question"],encoded(pending["ids"]).decode(),time()+self.lifetime,ticket.room,ticket.lease))
            else:
                db.execute("DELETE FROM department_confirmations WHERE room=? AND lease=?",(ticket.room,ticket.lease))

    def prune(self):
        with self.transaction() as db:
            db.execute("DELETE FROM rooms WHERE expires<=?",(monotonic(),))
            db.execute("DELETE FROM department_confirmations WHERE expires<=?",(time(),))

    def close(self):
        with self.lock:self.db.close()
