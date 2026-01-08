#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
模拟演示脚本

演示三种场景：
1. 完整信息 → 直接通知司机
2. 缺失地址 → 追问 → 补充后通知司机
3. 低置信度 → 转人工
"""
import asyncio
import sys
from pathlib import Path

# 添加项目根目录
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from loguru import logger

from server.db import get_db
from server.db.models import Task, TaskStatus, DispatchInfo
from server.services.dispatch_parser import DispatchParser
from server.services.clarifier import Clarifier, ClarificationFlow
from server.config import get_settings


def setup_logging():
    """配置日志"""
    logger.remove()
    logger.add(
        sys.stderr,
        level="INFO",
        format="<green>{time:HH:mm:ss}</green> | <level>{level: <8}</level> | <level>{message}</level>"
    )


def print_separator(title: str):
    """打印分隔线"""
    print()
    print("=" * 60)
    print(f"  {title}")
    print("=" * 60)
    print()


def generate_task_id() -> str:
    """生成任务ID"""
    import time
    import uuid
    timestamp = time.strftime("%Y%m%d")
    random_part = uuid.uuid4().hex[:4].upper()
    return f"T{timestamp}-{random_part}"


class DemoSimulator:
    """演示模拟器"""
    
    def __init__(self):
        self.db = get_db()
        self.parser = DispatchParser()
        self.clarifier = Clarifier()
        self.clarification_flow = ClarificationFlow()
        self.settings = get_settings()
    
    async def demo_complete_info(self):
        """场景1：完整信息 → 直接通知司机"""
        print_separator("场景1：完整信息 → 直接通知司机")
        
        # 模拟消息
        message = """明早9点，装货地址北京市朝阳区XX物流园，卸货地址上海市浦东新区YY仓库，货物钢材，20吨"""
        
        print(f"📩 收到消息：{message}")
        print()
        
        # 解析
        print("🔍 调用 qwen3-max 解析...")
        info = await self.parser.parse(message)
        
        print(f"   起点：{info.origin or '未提供'}")
        print(f"   终点：{info.destination or '未提供'}")
        print(f"   货物：{info.cargo or '未提供'}")
        print(f"   重量：{info.weight or '未提供'}")
        print(f"   时间：{info.time or '未提供'}")
        print(f"   置信度：{info.confidence:.2%}")
        print()
        
        # 创建任务
        task_id = generate_task_id()
        task = Task.from_dispatch_info(task_id, info, message)
        task.status = TaskStatus.NEW
        self.db.create_task(task)
        print(f"✅ 创建任务：{task_id}")
        
        # 检查缺失字段
        missing = self.clarifier.check_missing_fields(info)
        print(f"   缺失字段：{missing if missing else '无'}")
        
        if not missing:
            # 生成确认消息
            reply = self.clarifier.format_complete_confirmation(task, info)
            print()
            print("📤 客户群回复：")
            print("-" * 40)
            print(reply)
            print("-" * 40)
            
            # 生成司机通知
            driver_msg = self.clarifier.format_driver_notification(task)
            print()
            print("📤 司机群通知：")
            print("-" * 40)
            print(driver_msg)
            print("-" * 40)
            
            # 更新状态
            task.status = TaskStatus.NOTIFIED_DRIVER
            self.db.update_task_status(task_id, TaskStatus.NOTIFIED_DRIVER)
            print()
            print(f"✅ 任务状态更新为：{task.status.value}")
    
    async def demo_missing_address(self):
        """场景2：缺失地址 → 追问"""
        print_separator("场景2：缺失地址 → 追问")
        
        # 模拟消息（缺少卸货地址）
        message = """明早9点，从北京市朝阳区XX物流园发货，货物钢材，20吨"""
        
        print(f"📩 收到消息：{message}")
        print()
        
        # 解析
        print("🔍 调用 qwen3-max 解析...")
        info = await self.parser.parse(message)
        
        print(f"   起点：{info.origin or '未提供'}")
        print(f"   终点：{info.destination or '未提供'}")
        print(f"   货物：{info.cargo or '未提供'}")
        print(f"   重量：{info.weight or '未提供'}")
        print(f"   时间：{info.time or '未提供'}")
        print(f"   置信度：{info.confidence:.2%}")
        print()
        
        # 创建任务
        task_id = generate_task_id()
        task = Task.from_dispatch_info(task_id, info, message)
        task.status = TaskStatus.NEW
        self.db.create_task(task)
        print(f"✅ 创建任务：{task_id}")
        
        # 检查缺失字段
        missing = self.clarifier.check_missing_fields(info)
        print(f"   缺失字段：{missing}")
        
        if missing:
            # 生成追问消息
            reply, need_wait, _ = self.clarification_flow.process(task, info)
            
            # 更新状态为待确认
            task.status = TaskStatus.PENDING_CONFIRM
            self.db.update_task_status(task_id, TaskStatus.PENDING_CONFIRM)
            
            print()
            print("📤 客户群回复（含追问）：")
            print("-" * 40)
            print(reply)
            print("-" * 40)
            print()
            print(f"⏳ 任务状态更新为：{task.status.value}")
            print()
            print("💡 等待用户补充信息后，继续处理...")
    
    async def demo_low_confidence(self):
        """场景3：低置信度 → 转人工"""
        print_separator("场景3：低置信度 → 转人工")
        
        # 模拟模糊消息
        message = """帮我安排一下运输的事情"""
        
        print(f"📩 收到消息：{message}")
        print()
        
        # 解析
        print("🔍 调用 qwen3-max 解析...")
        info = await self.parser.parse(message)
        
        # 强制设置低置信度（模拟）
        info.confidence = 0.3
        
        print(f"   起点：{info.origin or '未提供'}")
        print(f"   终点：{info.destination or '未提供'}")
        print(f"   货物：{info.cargo or '未提供'}")
        print(f"   重量：{info.weight or '未提供'}")
        print(f"   时间：{info.time or '未提供'}")
        print(f"   置信度：{info.confidence:.2%}")
        print()
        
        # 创建任务
        task_id = generate_task_id()
        task = Task.from_dispatch_info(task_id, info, message)
        task.status = TaskStatus.NEW
        self.db.create_task(task)
        print(f"✅ 创建任务：{task_id}")
        
        # 检查置信度
        threshold = self.settings.parser.confidence_threshold
        print(f"   置信度阈值：{threshold:.2%}")
        
        if info.confidence < threshold:
            # 更新状态为需人工
            task.status = TaskStatus.MANUAL
            self.db.update_task_status(task_id, TaskStatus.MANUAL)
            
            # 客户群简单确认
            customer_reply = f"""✅ 收到您的调度请求

任务号：{task.task_id}

您的请求正在处理中，稍后会有专人跟进。"""
            
            print()
            print("📤 客户群回复：")
            print("-" * 40)
            print(customer_reply)
            print("-" * 40)
            
            # 内部群告警
            alert_msg = self.clarifier.format_low_confidence_alert(task)
            print()
            print("🔔 内部群告警：")
            print("-" * 40)
            print(alert_msg)
            print("-" * 40)
            print()
            print(f"⚠️ 任务状态更新为：{task.status.value}")
    
    async def run_all(self):
        """运行所有演示"""
        print()
        print("🚀 微信派单系统 Demo5 - 模拟演示")
        print("   Computer Use 模式：视觉截图 → 规划决策 → 动作执行")
        print()
        
        await self.demo_complete_info()
        await self.demo_missing_address()
        await self.demo_low_confidence()
        
        print_separator("演示完成")
        print("📊 查看任务看板：http://localhost:8705")
        print()


async def main():
    setup_logging()
    simulator = DemoSimulator()
    await simulator.run_all()


if __name__ == "__main__":
    asyncio.run(main())

