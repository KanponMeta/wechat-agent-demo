#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
创建测试任务

用于填充看板数据
"""
import sys
from pathlib import Path

# 添加项目根目录
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

import time
import uuid
from datetime import datetime

from server.db import get_db
from server.db.models import Task, TaskStatus


def generate_task_id() -> str:
    """生成任务ID"""
    timestamp = time.strftime("%Y%m%d")
    random_part = uuid.uuid4().hex[:4].upper()
    return f"T{timestamp}-{random_part}"


def create_test_tasks():
    """创建测试任务"""
    db = get_db()
    
    # 新建状态的任务
    new_tasks = [
        {
            "origin": "北京市朝阳区物流园",
            "destination": "上海市浦东新区仓库",
            "cargo": "电子产品",
            "weight": "5吨",
            "time": "明早9点",
            "confidence": 0.85,
            "sender": "张经理",
        },
        {
            "origin": "广州市白云区",
            "destination": "深圳市南山区",
            "cargo": "建材",
            "weight": "10吨",
            "time": "今天下午",
            "confidence": 0.78,
            "sender": "李总",
        },
    ]
    
    # 待确认状态的任务（缺少信息）
    pending_tasks = [
        {
            "origin": "杭州市西湖区",
            "destination": None,  # 缺少终点
            "cargo": "服装",
            "weight": "2吨",
            "time": "周五",
            "confidence": 0.72,
            "sender": "王总",
            "question_count": 1,
        },
        {
            "origin": None,  # 缺少起点
            "destination": "成都市高新区",
            "cargo": "机械配件",
            "weight": "8吨",
            "time": "下周一",
            "confidence": 0.68,
            "sender": "陈经理",
            "question_count": 1,
        },
    ]
    
    # 已通知司机的任务
    notified_tasks = [
        {
            "origin": "武汉市江汉区物流中心",
            "destination": "长沙市雨花区仓储",
            "cargo": "食品",
            "weight": "15吨",
            "time": "明天上午",
            "confidence": 0.92,
            "sender": "周总",
        },
        {
            "origin": "南京市鼓楼区",
            "destination": "合肥市包河区",
            "cargo": "化工原料",
            "weight": "20吨",
            "time": "后天",
            "confidence": 0.88,
            "sender": "赵经理",
        },
        {
            "origin": "天津市滨海新区",
            "destination": "石家庄市裕华区",
            "cargo": "钢材",
            "weight": "30吨",
            "time": "本周五",
            "confidence": 0.95,
            "sender": "刘总",
        },
    ]
    
    print("创建测试任务...")
    print()
    
    # 创建新建任务
    for data in new_tasks:
        task_id = generate_task_id()
        task = Task(
            task_id=task_id,
            origin=data["origin"],
            destination=data["destination"],
            cargo=data["cargo"],
            weight=data["weight"],
            time=data["time"],
            confidence=data["confidence"],
            sender=data["sender"],
            chat_name="客户调度群",
            status=TaskStatus.NEW,
        )
        db.create_task(task)
        print(f"✅ [新建] {task_id}: {data['origin']} → {data['destination']}")
    
    # 创建待确认任务
    for data in pending_tasks:
        task_id = generate_task_id()
        task = Task(
            task_id=task_id,
            origin=data["origin"],
            destination=data["destination"],
            cargo=data["cargo"],
            weight=data["weight"],
            time=data["time"],
            confidence=data["confidence"],
            sender=data["sender"],
            chat_name="客户调度群",
            status=TaskStatus.PENDING_CONFIRM,
            question_count=data.get("question_count", 0),
        )
        db.create_task(task)
        missing = []
        if not data["origin"]:
            missing.append("起点")
        if not data["destination"]:
            missing.append("终点")
        print(f"⏳ [待确认] {task_id}: 缺少 {', '.join(missing)}")
    
    # 创建已通知司机任务
    for data in notified_tasks:
        task_id = generate_task_id()
        task = Task(
            task_id=task_id,
            origin=data["origin"],
            destination=data["destination"],
            cargo=data["cargo"],
            weight=data["weight"],
            time=data["time"],
            confidence=data["confidence"],
            sender=data["sender"],
            chat_name="客户调度群",
            status=TaskStatus.NOTIFIED_DRIVER,
        )
        db.create_task(task)
        print(f"✓ [已通知] {task_id}: {data['origin']} → {data['destination']}")
    
    print()
    print(f"共创建 {len(new_tasks) + len(pending_tasks) + len(notified_tasks)} 个测试任务")
    print("查看看板：http://192.168.50.213:8705")


if __name__ == "__main__":
    create_test_tasks()

