"""SQLite persistence. Uses a connection per operation, WAL, and transactional writes."""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

NAME = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def validate_project(name):
    if not isinstance(name, str) or not NAME.fullmatch(name):
        raise ValueError("project_id: use 1-64 letters, digits, _ or -")
    return name


def norm_text(value, max_chars=250_000):
    if not isinstance(value, str):
        raise ValueError("Text must be a string")
    if len(value) > max_chars:
        raise ValueError(f"Text exceeds maximum of {max_chars} characters")
    return value.replace("\x00", "")


class Store:
    def __init__(self, directory):
        self.root = Path(directory).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.db_file = self.root / "continuity.sqlite3"
        self.exports = self.root / "exports"
        self.exports.mkdir(exist_ok=True)
        self._initialize()

    def token(self):
        filename = self.root / ".local_access_token"
        if not filename.exists():
            # Exclusive creation avoids accidental regeneration on parallel startups.
            try:
                with filename.open("x", encoding="utf-8") as f:
                    f.write(secrets.token_urlsafe(36))
                if os.name != "nt":
                    filename.chmod(0o600)
            except FileExistsError:
                pass
        return filename.read_text(encoding="utf-8").strip()

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.db_file, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("PRAGMA busy_timeout = 10000")
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def _initialize(self):
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS projects (
                    project_id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS conversations (
                    id INTEGER PRIMARY KEY,
                    project_id TEXT NOT NULL REFERENCES projects(project_id),
                    source TEXT NOT NULL,
                    external_id TEXT NOT NULL,
                    title TEXT NOT NULL DEFAULT '',
                    url TEXT NOT NULL DEFAULT '',
                    first_seen_at TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL,
                    UNIQUE(project_id,source,external_id)
                );
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY,
                    conversation_id INTEGER NOT NULL REFERENCES conversations(id),
                    message_key TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    content_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(conversation_id,message_key)
                );
                CREATE INDEX IF NOT EXISTS idx_messages_conversation ON messages(conversation_id,id);
                CREATE TABLE IF NOT EXISTS message_revisions (
                    id INTEGER PRIMARY KEY,
                    message_id INTEGER NOT NULL REFERENCES messages(id),
                    content TEXT NOT NULL,
                    recorded_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS checkpoints (
                    id INTEGER PRIMARY KEY,
                    project_id TEXT NOT NULL REFERENCES projects(project_id),
                    title TEXT NOT NULL,
                    content TEXT NOT NULL,
                    origin TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_cp_project ON checkpoints(project_id,id);
                CREATE TABLE IF NOT EXISTS exports (
                    id INTEGER PRIMARY KEY,
                    project_id TEXT NOT NULL REFERENCES projects(project_id),
                    export_mode TEXT NOT NULL,
                    path TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
            """)
            if "source_order" not in {r[1] for r in db.execute("PRAGMA table_info(messages)")}:
                db.execute("ALTER TABLE messages ADD COLUMN source_order INTEGER")
            db.execute("""CREATE TABLE IF NOT EXISTS recovery_runs (
                id INTEGER PRIMARY KEY,
                conversation_id INTEGER NOT NULL REFERENCES conversations(id),
                recorded_at TEXT NOT NULL,
                outcome TEXT NOT NULL,
                reached_top INTEGER NOT NULL,
                steps INTEGER NOT NULL,
                observed_count INTEGER NOT NULL,
                matched_count INTEGER NOT NULL
            )""")

    def ensure_project(self, project_id):
        project_id = validate_project(project_id)
        timestamp = now()
        with self.connect() as db:
            db.execute("INSERT OR IGNORE INTO projects(project_id,created_at,updated_at) VALUES(?,?,?)", (project_id,timestamp,timestamp))
        return project_id

    def ingest(self, payload):
        """Upsert messages atomically. Changes retain the prior body in revisions."""
        project = self.ensure_project(payload.get("project_id", "default"))
        source = payload.get("source")
        if source not in ("chatgpt", "gemini", "import", "demo"):
            raise ValueError("Unsupported source")
        ext_id = norm_text(payload.get("conversation_id", ""), 512)
        if not ext_id.strip():
            raise ValueError("conversation_id is required")
        title = norm_text(payload.get("title", ""), 300)
        url = norm_text(payload.get("url", ""), 2048)
        messages = payload.get("messages")
        if not isinstance(messages, list) or not 1 <= len(messages) <= 100:
            raise ValueError("Provide 1 to 100 messages per batch")
        timestamp = now()
        inserted = updated = unchanged = 0
        with self.connect() as db:
            db.execute("""INSERT INTO conversations(project_id,source,external_id,title,url,first_seen_at,last_seen_at)
                 VALUES (?,?,?,?,?,?,?) ON CONFLICT(project_id,source,external_id)
                 DO UPDATE SET title=excluded.title,url=excluded.url,last_seen_at=excluded.last_seen_at""",
                (project,source,ext_id,title,url,timestamp,timestamp))
            cid = db.execute("SELECT id FROM conversations WHERE project_id=? AND source=? AND external_id=?", (project,source,ext_id)).fetchone()["id"]
            for msg in messages:
                if not isinstance(msg, dict):
                    raise ValueError("Each message must be an object")
                key = norm_text(msg.get("message_key", ""), 256)
                role = msg.get("role")
                content = norm_text(msg.get("content", ""))
                if not key or role not in ("user","assistant","system","tool") or not content.strip():
                    raise ValueError("Each message needs message_key, role and nonempty content")
                content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
                old = db.execute("SELECT id,content,content_hash FROM messages WHERE conversation_id=? AND message_key=?", (cid,key)).fetchone()
                if old is None:
                    db.execute("""INSERT INTO messages(conversation_id,message_key,role,content,content_hash,created_at,updated_at)
                        VALUES (?,?,?,?,?,?,?)""", (cid,key,role,content,content_hash,timestamp,timestamp))
                    inserted += 1
                elif old["content_hash"] != content_hash:
                    db.execute("INSERT INTO message_revisions(message_id,content,recorded_at) VALUES(?,?,?)", (old["id"],old["content"],timestamp))
                    db.execute("UPDATE messages SET role=?,content=?,content_hash=?,updated_at=? WHERE id=?", (role,content,content_hash,timestamp,old["id"]))
                    updated += 1
                else:
                    unchanged += 1
            if inserted or updated:
                db.execute("UPDATE projects SET updated_at=? WHERE project_id=?", (timestamp,project))
        return {"project_id":project,"inserted":inserted,"updated":updated,"unchanged":unchanged}

    def record_recovery(self, payload):
        """Persist browser-recovered sequence and bounded coverage evidence.

        Scroll observations alone cannot certify original history completeness.
        Only the real stored message keys are assigned a chronology index.
        """
        project = validate_project(payload.get("project_id"))
        source = payload.get("source")
        if source not in ("chatgpt", "gemini"):
            raise ValueError("Unsupported history source")
        external_id = norm_text(payload.get("conversation_id", ""), 512)
        if not external_id.strip():
            raise ValueError("conversation_id missing")
        keys = payload.get("keys")
        if not isinstance(keys, list) or len(keys) > 15000:
            raise ValueError("History index must have 0..15000 keys")
        if not all(isinstance(k, str) and 0 < len(k) <= 256 for k in keys):
            raise ValueError("Invalid message key in history index")
        if len(set(keys)) != len(keys):
            raise ValueError("Duplicate keys in recovery index")
        steps = payload.get("steps", 0)
        if type(steps) is not int or not 0 <= steps <= 20000:
            raise ValueError("Invalid recovery step count")
        observed = payload.get("observed_count", len(keys))
        if type(observed) is not int or not 0 <= observed <= 15000:
            raise ValueError("Invalid observed count")
        outcome = payload.get("outcome", "unknown")
        if outcome not in ("concluso", "limite_raggiunto", "viewport_esplorato", "parziale", "interrotto", "arrestato", "non_avviato"):
            raise ValueError("Invalid outcome")
        reached_top = bool(payload.get("reached_top", False)) and outcome in ("concluso", "viewport_esplorato")
        with self.connect() as db:
            c = db.execute("""SELECT id FROM conversations WHERE project_id=? AND source=? AND external_id=?""",
                           (project, source, external_id)).fetchone()
            if c is None:
                raise ValueError("Conversation not found; capture messages first")
            cid = c["id"]
            matched = 0
            for index, key in enumerate(keys):
                cursor = db.execute("UPDATE messages SET source_order=? WHERE conversation_id=? AND message_key=?",
                                    (index, cid, key))
                matched += cursor.rowcount
            db.execute("""INSERT INTO recovery_runs(conversation_id,recorded_at,outcome,reached_top,steps,observed_count,matched_count)
                VALUES(?,?,?,?,?,?,?)""", (cid,now(),outcome,int(reached_top),steps,observed,matched))
        return {"project_id":project,"matched":matched,"observed":observed,
                "reached_top":reached_top,"outcome":outcome,
                "source_history_complete":False}

    def add_checkpoint(self, project_id, title, content, origin="manual"):
        project_id = self.ensure_project(project_id)
        title = norm_text(title or "Checkpoint", 240)
        content = norm_text(content, 100_000)
        if not content.strip():
            raise ValueError("Checkpoint content cannot be empty")
        if origin not in ("manual","mcp","import","auto"):
            raise ValueError("Invalid checkpoint origin")
        with self.connect() as db:
            cur = db.execute("INSERT INTO checkpoints(project_id,title,content,origin,created_at) VALUES(?,?,?,?,?)", (project_id,title,content,origin,now()))
            db.execute("UPDATE projects SET updated_at=? WHERE project_id=?", (now(),project_id))
            return {"checkpoint_id":cur.lastrowid,"project_id":project_id}

    def list_projects(self):
        with self.connect() as db:
            return [dict(x) for x in db.execute("""SELECT p.project_id,p.created_at,p.updated_at,
                    (SELECT COUNT(*) FROM conversations c WHERE c.project_id=p.project_id) conversation_count,
                    (SELECT COUNT(*) FROM messages m JOIN conversations c ON m.conversation_id=c.id WHERE c.project_id=p.project_id) message_count,
                    (SELECT COUNT(*) FROM checkpoints k WHERE k.project_id=p.project_id) checkpoint_count
                    FROM projects p ORDER BY p.updated_at DESC""")]

    def list_conversations(self, project_id):
        """Expose independently addressable conversations, even in legacy mixed projects."""
        project_id = validate_project(project_id)
        with self.connect() as db:
            if not db.execute('SELECT 1 FROM projects WHERE project_id=?', (project_id,)).fetchone():
                raise ValueError('Unknown project_id')
            return [dict(r) for r in db.execute("""
                SELECT c.id AS conversation_db_id,c.project_id,c.source,c.external_id,c.title,c.url,
                       c.first_seen_at,c.last_seen_at, COUNT(m.id) AS message_count
                  FROM conversations c LEFT JOIN messages m ON m.conversation_id=c.id
                 WHERE c.project_id=?
                 GROUP BY c.id ORDER BY c.last_seen_at DESC, c.id DESC
            """, (project_id,))]

    def project_data(self, project_id, conversation_db_id=None):
        """Return project data, optionally scoped to exactly one registered conversation.

        Scoped reports MUST NOT import checkpoints or revisions from unrelated chats.
        """
        project_id = validate_project(project_id)
        scope = None
        if conversation_db_id is not None:
            if type(conversation_db_id) is not int or conversation_db_id <= 0:
                raise ValueError('conversation_db_id must be a positive integer')
            scope = conversation_db_id
        with self.connect() as db:
            project = db.execute('SELECT * FROM projects WHERE project_id=?',(project_id,)).fetchone()
            if not project:raise ValueError('Unknown project_id')
            if scope is not None:
                selected = db.execute('SELECT id FROM conversations WHERE project_id=? AND id=?',(project_id,scope)).fetchone()
                if selected is None:raise ValueError('Conversation not found in project')
            where = 'c.project_id=?' + (' AND c.id=?' if scope is not None else '')
            params=(project_id,scope) if scope is not None else (project_id,)
            conv = [dict(r) for r in db.execute('SELECT c.* FROM conversations c WHERE '+where+' ORDER BY c.id', params)]
            msgs = [dict(r) for r in db.execute('''SELECT m.*,c.source,c.external_id,c.title AS conversation_title
                FROM messages m JOIN conversations c ON c.id=m.conversation_id WHERE '''+where+
                ' ORDER BY c.id,(m.source_order IS NULL),m.source_order,m.id',params)]
            total_conversations = db.execute('SELECT COUNT(*) FROM conversations WHERE project_id=?',(project_id,)).fetchone()[0]
            cp = [] if scope is not None and total_conversations>1 else [dict(r) for r in db.execute('SELECT * FROM checkpoints WHERE project_id=? ORDER BY id',(project_id,))]
            recoveries = [dict(r) for r in db.execute('''SELECT r.*,c.external_id,c.source,c.title FROM recovery_runs r
                JOIN conversations c ON c.id=r.conversation_id WHERE '''+where+' ORDER BY r.id DESC LIMIT 30',params)]
            revisions = [dict(r) for r in db.execute('''SELECT mr.* FROM message_revisions mr JOIN messages m ON mr.message_id=m.id
                JOIN conversations c ON m.conversation_id=c.id WHERE '''+where+' ORDER BY mr.id',params)]
        return {'project':dict(project),'conversations':conv,'messages':msgs,'checkpoints':cp,
                'message_revisions':revisions,'recovery_runs':recoveries,
                'conversation_db_id':scope}

    def search(self, project_id, query, limit=20):
        project_id = validate_project(project_id)
        query = norm_text(query, 300).strip()
        if not query:
            return []
        limit = max(1,min(int(limit),100))
        escaped = query.replace('\\', '\\\\').replace('%','\\%').replace('_','\\_')
        with self.connect() as db:
            return [dict(x) for x in db.execute("""SELECT m.id,m.role,m.content,c.title,c.source,c.external_id
                FROM messages m JOIN conversations c ON c.id=m.conversation_id
                WHERE c.project_id=? AND m.content LIKE ? ESCAPE '\\' ORDER BY m.id DESC LIMIT ?""", (project_id, '%'+escaped+'%',limit))]

    def last_exported(self, project_id, mode="summary"):
        with self.connect() as db:
            return db.execute("SELECT created_at,path FROM exports WHERE project_id=? AND export_mode=? ORDER BY id DESC LIMIT 1", (project_id,mode)).fetchone()

    def record_export(self, project_id, mode, path):
        with self.connect() as db:
            db.execute("INSERT INTO exports(project_id,export_mode,path,created_at) VALUES(?,?,?,?)", (project_id,mode,str(path),now()))
