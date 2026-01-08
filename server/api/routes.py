"""
REST API 路由
"""
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from server.db import get_db, TaskStatus

router = APIRouter(prefix="/api")


# ========== 请求/响应模型 ==========

class UpdateTaskStatusRequest(BaseModel):
    """更新任务状态请求"""
    status: str


# ========== 任务 API ==========

@router.get("/tasks")
async def list_tasks(status: Optional[str] = None, limit: int = 100):
    """获取任务列表"""
    db = get_db()
    
    if status:
        try:
            task_status = TaskStatus(status)
            tasks = db.get_tasks_by_status(task_status)
        except ValueError:
            raise HTTPException(status_code=400, detail=f"无效的状态: {status}")
    else:
        tasks = db.get_all_tasks(limit=limit)
    
    return {
        "tasks": [task.to_dict() for task in tasks],
        "count": len(tasks)
    }


@router.get("/tasks/{task_id}")
async def get_task(task_id: str):
    """获取任务详情"""
    db = get_db()
    task = db.get_task(task_id)
    
    if not task:
        raise HTTPException(status_code=404, detail=f"任务不存在: {task_id}")
    
    return task.to_dict()


@router.get("/tasks/{task_id}/events")
async def get_task_events(task_id: str):
    """获取任务事件"""
    db = get_db()
    
    task = db.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail=f"任务不存在: {task_id}")
    
    events = db.get_events(task_id=task_id)
    return {
        "events": [
            {
                "event_id": e.event_id,
                "task_id": e.task_id,
                "event_type": e.event_type,
                "payload": e.payload,
                "created_at": e.created_at.isoformat()
            }
            for e in events
        ],
        "count": len(events)
    }


@router.patch("/tasks/{task_id}/status")
async def update_task_status(task_id: str, request: UpdateTaskStatusRequest):
    """更新任务状态"""
    db = get_db()
    
    task = db.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail=f"任务不存在: {task_id}")
    
    try:
        new_status = TaskStatus(request.status)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"无效的状态: {request.status}")
    
    success = db.update_task_status(task_id, new_status)
    if not success:
        raise HTTPException(status_code=500, detail="更新状态失败")
    
    db.add_event(task_id, "STATUS_CHANGED", f"状态变更为: {new_status.value}")
    
    return {"success": True, "new_status": new_status.value}


# ========== 事件 API ==========

@router.get("/events")
async def list_events(limit: int = 50):
    """获取最近事件"""
    db = get_db()
    events = db.get_events(limit=limit)
    
    return {
        "events": [
            {
                "event_id": e.event_id,
                "task_id": e.task_id,
                "event_type": e.event_type,
                "payload": e.payload,
                "created_at": e.created_at.isoformat()
            }
            for e in events
        ],
        "count": len(events)
    }


# ========== 统计 API ==========

@router.get("/stats")
async def get_stats():
    """获取统计数据"""
    db = get_db()
    return db.get_stats()


@router.get("/health")
async def health_check():
    """健康检查"""
    return {"status": "ok", "version": "1.0.0"}

