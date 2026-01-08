"""
数据库操作
"""
from loguru import logger

# 兼容处理：某些 Python 环境（如通过 pyenv 编译且未启用 sqlite）会缺少 `_sqlite3`，
# 导致标准库 `sqlite3` 无法导入。此时回退到 `pysqlite3-binary`（提供可用的 sqlite3 API）。
try:
    import sqlite3  # type: ignore
except ModuleNotFoundError as e:
    if getattr(e, "name", None) == "_sqlite3":
        try:
            import pysqlite3 as sqlite3  # type: ignore

            logger.warning(
                "检测到当前 Python 缺少 `_sqlite3`，已自动切换到 `pysqlite3` 作为 sqlite3 实现。"
            )
        except Exception as inner:
            raise ModuleNotFoundError(
                "当前 Python 缺少 `_sqlite3`，且未安装 `pysqlite3-binary`。请先安装依赖后重试。"
            ) from inner
    else:
        raise
import uuid
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from .models import Event, Task, TaskStatus, Thread


class Database:
    """SQLite 数据库"""
    
    def __init__(self, db_path: str = "data/tasks.db"):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()
    
    def _get_conn(self) -> sqlite3.Connection:
        """获取数据库连接"""
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn
    
    def _init_db(self):
        """初始化数据库表"""
        conn = self._get_conn()
        try:
            cursor = conn.cursor()
            
            # 任务表
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS tasks (
                    task_id TEXT PRIMARY KEY,
                    origin TEXT,
                    destination TEXT,
                    cargo TEXT,
                    weight TEXT,
                    time TEXT,
                    status TEXT DEFAULT '新建',
                    confidence REAL DEFAULT 0.0,
                    question_count INTEGER DEFAULT 0,
                    raw_message TEXT,
                    sender TEXT,
                    chat_name TEXT,
                    created_at TEXT,
                    updated_at TEXT
                )
            """)
            
            # 事件表
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS events (
                    event_id TEXT PRIMARY KEY,
                    task_id TEXT,
                    event_type TEXT,
                    payload TEXT,
                    created_at TEXT
                )
            """)
            
            # 对话轮次表
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS threads (
                    thread_id TEXT PRIMARY KEY,
                    task_id TEXT UNIQUE,
                    question_count INTEGER DEFAULT 0,
                    last_questioned_fields TEXT,
                    created_at TEXT,
                    updated_at TEXT
                )
            """)
            
            # 消息去重表
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS processed_messages (
                    msg_hash TEXT PRIMARY KEY,
                    chat_name TEXT,
                    processed_at TEXT
                )
            """)
            
            conn.commit()
            logger.info(f"数据库初始化完成: {self.db_path}")
        finally:
            conn.close()
    
    # ========== 任务操作 ==========
    
    def create_task(self, task: Task) -> bool:
        """创建任务"""
        conn = self._get_conn()
        try:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO tasks (
                    task_id, origin, destination, cargo, weight, time,
                    status, confidence, question_count,
                    raw_message, sender, chat_name,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                task.task_id, task.origin, task.destination,
                task.cargo, task.weight, task.time,
                task.status.value if isinstance(task.status, TaskStatus) else task.status,
                task.confidence, task.question_count,
                task.raw_message, task.sender, task.chat_name,
                task.created_at.isoformat(), task.updated_at.isoformat()
            ))
            conn.commit()
            logger.debug(f"任务创建成功: {task.task_id}")
            return True
        except Exception as e:
            logger.error(f"创建任务失败: {e}")
            return False
        finally:
            conn.close()
    
    def get_task(self, task_id: str) -> Optional[Task]:
        """获取任务"""
        conn = self._get_conn()
        try:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM tasks WHERE task_id = ?", (task_id,))
            row = cursor.fetchone()
            if row:
                return self._row_to_task(row)
            return None
        finally:
            conn.close()
    
    def get_all_tasks(self, limit: int = 100) -> List[Task]:
        """获取所有任务"""
        conn = self._get_conn()
        try:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT * FROM tasks ORDER BY created_at DESC LIMIT ?",
                (limit,)
            )
            return [self._row_to_task(row) for row in cursor.fetchall()]
        finally:
            conn.close()
    
    def get_tasks_by_status(self, status: TaskStatus) -> List[Task]:
        """按状态获取任务"""
        conn = self._get_conn()
        try:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT * FROM tasks WHERE status = ? ORDER BY created_at DESC",
                (status.value,)
            )
            return [self._row_to_task(row) for row in cursor.fetchall()]
        finally:
            conn.close()
    
    def update_task(self, task: Task) -> bool:
        """更新任务"""
        conn = self._get_conn()
        try:
            cursor = conn.cursor()
            cursor.execute("""
                UPDATE tasks SET
                    origin = ?, destination = ?, cargo = ?, weight = ?, time = ?,
                    status = ?, confidence = ?, question_count = ?,
                    updated_at = ?
                WHERE task_id = ?
            """, (
                task.origin, task.destination, task.cargo, task.weight, task.time,
                task.status.value if isinstance(task.status, TaskStatus) else task.status,
                task.confidence, task.question_count,
                datetime.now().isoformat(),
                task.task_id
            ))
            conn.commit()
            return cursor.rowcount > 0
        finally:
            conn.close()
    
    def update_task_status(self, task_id: str, status: TaskStatus) -> bool:
        """更新任务状态"""
        conn = self._get_conn()
        try:
            cursor = conn.cursor()
            cursor.execute(
                "UPDATE tasks SET status = ?, updated_at = ? WHERE task_id = ?",
                (status.value, datetime.now().isoformat(), task_id)
            )
            conn.commit()
            return cursor.rowcount > 0
        finally:
            conn.close()
    
    def _row_to_task(self, row: sqlite3.Row) -> Task:
        """Row 转 Task"""
        return Task(
            task_id=row["task_id"],
            origin=row["origin"],
            destination=row["destination"],
            cargo=row["cargo"],
            weight=row["weight"],
            time=row["time"],
            status=TaskStatus(row["status"]),
            confidence=row["confidence"] or 0.0,
            question_count=row["question_count"] or 0,
            raw_message=row["raw_message"],
            sender=row["sender"],
            chat_name=row["chat_name"],
            created_at=datetime.fromisoformat(row["created_at"]) if row["created_at"] else datetime.now(),
            updated_at=datetime.fromisoformat(row["updated_at"]) if row["updated_at"] else datetime.now(),
        )
    
    # ========== 事件操作 ==========
    
    def add_event(self, task_id: str, event_type: str, payload: str = None) -> str:
        """添加事件"""
        event_id = f"evt-{uuid.uuid4().hex[:12]}"
        conn = self._get_conn()
        try:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO events (event_id, task_id, event_type, payload, created_at)
                VALUES (?, ?, ?, ?, ?)
            """, (event_id, task_id, event_type, payload, datetime.now().isoformat()))
            conn.commit()
            return event_id
        finally:
            conn.close()
    
    def get_events(self, task_id: str = None, limit: int = 50) -> List[Event]:
        """获取事件"""
        conn = self._get_conn()
        try:
            cursor = conn.cursor()
            if task_id:
                cursor.execute(
                    "SELECT * FROM events WHERE task_id = ? ORDER BY created_at DESC LIMIT ?",
                    (task_id, limit)
                )
            else:
                cursor.execute(
                    "SELECT * FROM events ORDER BY created_at DESC LIMIT ?",
                    (limit,)
                )
            return [
                Event(
                    event_id=row["event_id"],
                    task_id=row["task_id"],
                    event_type=row["event_type"],
                    payload=row["payload"],
                    created_at=datetime.fromisoformat(row["created_at"]) if row["created_at"] else datetime.now()
                )
                for row in cursor.fetchall()
            ]
        finally:
            conn.close()
    
    # ========== 对话轮次操作 ==========
    
    def get_or_create_thread(self, task_id: str) -> Thread:
        """获取或创建对话轮次"""
        conn = self._get_conn()
        try:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM threads WHERE task_id = ?", (task_id,))
            row = cursor.fetchone()
            
            if row:
                return Thread(
                    thread_id=row["thread_id"],
                    task_id=row["task_id"],
                    question_count=row["question_count"] or 0,
                    last_questioned_fields=row["last_questioned_fields"] or "",
                    created_at=datetime.fromisoformat(row["created_at"]) if row["created_at"] else datetime.now(),
                    updated_at=datetime.fromisoformat(row["updated_at"]) if row["updated_at"] else datetime.now(),
                )
            
            # 创建新轮次
            thread_id = f"thr-{uuid.uuid4().hex[:12]}"
            now = datetime.now().isoformat()
            cursor.execute("""
                INSERT INTO threads (thread_id, task_id, question_count, last_questioned_fields, created_at, updated_at)
                VALUES (?, ?, 0, '', ?, ?)
            """, (thread_id, task_id, now, now))
            conn.commit()
            
            return Thread(
                thread_id=thread_id,
                task_id=task_id,
                question_count=0,
                last_questioned_fields=""
            )
        finally:
            conn.close()
    
    def update_thread(self, thread: Thread) -> Thread:
        """更新对话轮次"""
        conn = self._get_conn()
        try:
            cursor = conn.cursor()
            cursor.execute("""
                UPDATE threads SET
                    question_count = ?,
                    last_questioned_fields = ?,
                    updated_at = ?
                WHERE thread_id = ?
            """, (
                thread.question_count,
                thread.last_questioned_fields,
                datetime.now().isoformat(),
                thread.thread_id
            ))
            conn.commit()
            return thread
        finally:
            conn.close()
    
    # ========== 消息去重 ==========
    
    def is_message_processed(self, msg_hash: str) -> bool:
        """检查消息是否已处理"""
        conn = self._get_conn()
        try:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT 1 FROM processed_messages WHERE msg_hash = ?",
                (msg_hash,)
            )
            return cursor.fetchone() is not None
        finally:
            conn.close()
    
    def mark_message_processed(self, msg_hash: str, chat_name: str = None):
        """标记消息已处理"""
        conn = self._get_conn()
        try:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT OR IGNORE INTO processed_messages (msg_hash, chat_name, processed_at)
                VALUES (?, ?, ?)
            """, (msg_hash, chat_name, datetime.now().isoformat()))
            conn.commit()
        finally:
            conn.close()
    
    # ========== 统计 ==========
    
    def get_stats(self) -> dict:
        """获取统计数据"""
        conn = self._get_conn()
        try:
            cursor = conn.cursor()
            
            # 总数
            cursor.execute("SELECT COUNT(*) FROM tasks")
            total = cursor.fetchone()[0]
            
            # 按状态统计
            cursor.execute("""
                SELECT status, COUNT(*) as count
                FROM tasks
                GROUP BY status
            """)
            by_status = {row["status"]: row["count"] for row in cursor.fetchall()}
            
            # 今日新增
            today = datetime.now().strftime("%Y-%m-%d")
            cursor.execute(
                "SELECT COUNT(*) FROM tasks WHERE created_at LIKE ?",
                (f"{today}%",)
            )
            today_count = cursor.fetchone()[0]
            
            return {
                "total": total,
                "by_status": by_status,
                "today": today_count,
            }
        finally:
            conn.close()


# 全局数据库实例
_db: Optional[Database] = None


def get_db() -> Database:
    """获取全局数据库实例"""
    global _db
    if _db is None:
        _db = Database()
    return _db

