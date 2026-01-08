"""
追问模块

只问缺失项，最多 2 个问题
"""
from typing import List, Tuple

from loguru import logger

from server.config import get_settings
from server.db import get_db
from server.db.models import DispatchInfo, Task, TaskStatus, Thread


QUESTION_TEMPLATES = {
    "origin": "请提供装货地址（起点）",
    "destination": "请提供卸货地址（终点）",
}

FIELD_NAMES = {
    "origin": "装货地址/起点",
    "destination": "卸货地址/终点",
    "cargo": "货物",
    "weight": "重量",
    "time": "时间",
}


class Clarifier:
    """追问管理器"""
    
    def __init__(self):
        settings = get_settings()
        self.db = get_db()
        self.max_questions = settings.clarify.max_questions
        self.required_fields = settings.clarify.required_fields
    
    def check_missing_fields(self, info: DispatchInfo) -> List[str]:
        """检查缺失的必填字段"""
        missing = []
        
        for field in self.required_fields:
            value = getattr(info, field, None)
            if value is None or str(value).strip() == "":
                missing.append(field)
        
        return missing
    
    def should_ask(self, task: Task, missing_fields: List[str]) -> bool:
        """判断是否应该追问"""
        if not missing_fields:
            return False
        
        if task.question_count >= self.max_questions:
            logger.warning(f"任务 {task.task_id} 已达到最大追问次数 ({self.max_questions})")
            return False
        
        return True
    
    def generate_question(self, missing_fields: List[str], question_count: int) -> str:
        """生成追问消息（只问缺失项）"""
        if not missing_fields:
            return ""
        
        remaining_questions = self.max_questions - question_count
        fields_to_ask = missing_fields[:remaining_questions]
        
        questions = []
        for i, field in enumerate(fields_to_ask, 1):
            template = QUESTION_TEMPLATES.get(field, f"请提供{FIELD_NAMES.get(field, field)}")
            questions.append(f"{i}. {template}")
        
        return "\n".join(questions)
    
    def format_clarification_request(
        self,
        task: Task,
        info: DispatchInfo,
        missing_fields: List[str]
    ) -> str:
        """格式化追问请求消息"""
        lines = [
            "✅ 收到您的调度请求",
            "",
            "【任务信息确认】",
            f"• 起点：{info.origin or '未提供'}",
            f"• 终点：{info.destination or '未提供'}",
            f"• 货物：{info.cargo or '未提供'}",
            f"• 重量：{info.weight or '未提供'}",
            f"• 时间：{info.time or '未提供'}",
            "",
            f"任务号：{task.task_id}",
        ]
        
        if missing_fields:
            question_text = self.generate_question(missing_fields, task.question_count)
            if question_text:
                lines.extend([
                    "",
                    "⚠️ 请补充以下信息：",
                    question_text
                ])
        
        return "\n".join(lines)
    
    def format_complete_confirmation(self, task: Task, info: DispatchInfo) -> str:
        """格式化完整确认消息"""
        lines = [
            "✅ 收到您的调度请求",
            "",
            "【任务信息确认】",
            f"• 起点：{info.origin}",
            f"• 终点：{info.destination}",
            f"• 货物：{info.cargo or '未指定'}",
            f"• 重量：{info.weight or '未指定'}",
            f"• 时间：{info.time or '待定'}",
            "",
            f"任务号：{task.task_id}",
            "",
            "✓ 信息已确认，正在通知司机..."
        ]
        
        return "\n".join(lines)
    
    def format_driver_notification(self, task: Task) -> str:
        """格式化司机群通知"""
        lines = [
            "📦 【派单通知】",
            "",
            f"任务号：{task.task_id}",
            "━━━━━━━━━━━━━━━━",
            f"🚚 装货地：{task.origin or '待定'}",
            f"📍 卸货地：{task.destination or '待定'}",
            f"📦 货　物：{task.cargo or '未指定'}",
            f"⚖️ 重　量：{task.weight or '未知'}",
            f"⏰ 时　间：{task.time or '待定'}",
            "━━━━━━━━━━━━━━━━",
            "",
            "请有意接单的司机回复任务号确认！"
        ]
        return "\n".join(lines)
    
    def format_internal_log(
        self,
        task: Task,
        event_type: str,
        details: str = ""
    ) -> str:
        """格式化内部群日志"""
        from datetime import datetime
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        
        type_info = {
            "TASK_CREATED": ("📝", "任务创建"),
            "WAITING_INFO": ("⏳", "等待补充信息"),
            "NOTIFIED_DRIVER": ("✅", "已通知司机"),
            "LOW_CONFIDENCE": ("⚠️", "低置信度"),
            "PARSE_ERROR": ("❌", "解析失败"),
            "MANUAL_REQUIRED": ("🔔", "需人工处理"),
            "STEP_LIMIT": ("⚠️", "步数超限"),
        }
        
        emoji, type_name = type_info.get(event_type, ("📌", event_type))
        
        lines = [
            f"{emoji} [{timestamp}] {type_name}",
            f"任务号：{task.task_id}",
        ]
        
        if details:
            lines.append(f"详情：{details}")
        
        if event_type == "TASK_CREATED" and task.raw_message:
            raw = task.raw_message[:100]
            if len(task.raw_message) > 100:
                raw += "..."
            lines.append(f"原文：{raw}")
        
        return "\n".join(lines)
    
    def format_low_confidence_alert(self, task: Task) -> str:
        """格式化低置信度告警"""
        from datetime import datetime
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        
        lines = [
            f"⚠️ [{timestamp}] 低置信度告警",
            "",
            f"任务号：{task.task_id}",
            f"置信度：{task.confidence:.2%}",
            "",
            "【解析结果】",
            f"• 起点：{task.origin or '未提供'}",
            f"• 终点：{task.destination or '未提供'}",
            f"• 货物：{task.cargo or '未提供'}",
            f"• 重量：{task.weight or '未提供'}",
            f"• 时间：{task.time or '未提供'}",
            "",
            "【原始消息】",
            task.raw_message[:200] if task.raw_message else "无",
            "",
            "🔔 请人工介入处理！"
        ]
        
        return "\n".join(lines)


class ClarificationFlow:
    """追问流程控制器"""
    
    def __init__(self):
        self.clarifier = Clarifier()
        self.db = get_db()
        self.settings = get_settings()
    
    def process(
        self,
        task: Task,
        info: DispatchInfo
    ) -> Tuple[str, bool, List[str]]:
        """
        处理追问流程
        
        Returns:
            Tuple[reply, need_wait, missing_fields]
        """
        missing_fields = self.clarifier.check_missing_fields(info)
        
        if not missing_fields:
            reply = self.clarifier.format_complete_confirmation(task, info)
            return reply, False, []
        
        if self.clarifier.should_ask(task, missing_fields):
            reply = self.clarifier.format_clarification_request(task, info, missing_fields)
            
            task.question_count += 1
            self.db.update_task(task)
            
            return reply, True, missing_fields
        else:
            logger.warning(f"任务 {task.task_id} 已达最大追问次数，继续处理")
            reply = self.clarifier.format_clarification_request(task, info, [])
            return reply, False, missing_fields

