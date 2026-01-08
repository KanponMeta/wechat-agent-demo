"""
调度信息解析器

使用 qwen3-max 进行结构化信息抽取
"""
import json
import re
from typing import Optional

from loguru import logger

try:
    import dashscope
    from dashscope import Generation
    HAS_DASHSCOPE = True
except ImportError:
    HAS_DASHSCOPE = False
    logger.warning("dashscope 库未安装")

from server.config import get_settings
from server.db.models import DispatchInfo


# 结构化抽取的 Prompt
EXTRACTION_PROMPT = """你是一个物流调度信息提取助手。请从用户消息中提取以下字段：

**需要提取的字段：**
1. origin (起点/装货地址)
2. destination (终点/卸货地址)
3. cargo (货物名称)
4. weight (重量)
5. time (时间)

**输出要求：**
- 必须输出有效的 JSON 格式
- 如果某个字段未提及，设为 null
- 添加 confidence 字段表示整体置信度（0-1）
- 不要添加任何额外说明

**用户消息：**
{message}

**请直接输出 JSON（不要有其他内容）：**
"""


class RegexFallbackParser:
    """正则表达式兜底解析器"""
    
    ADDRESS_PATTERNS = [
        r'(?:装货地址|起点|从|出发地)[：:是]?\s*([^\n,，。]+)',
        r'(?:卸货地址|终点|到|目的地)[：:是]?\s*([^\n,，。]+)',
    ]
    
    CARGO_PATTERNS = [
        r'(?:货物|货品|物品)[：:是]?\s*([^\n,，。、]+)',
        r'(?:运|装|拉)\s*([^\n,，。\d]+?)(?:\d|$)',
    ]
    
    WEIGHT_PATTERNS = [
        r'(\d+(?:\.\d+)?)\s*(?:吨|t|T|kg|公斤|千克)',
        r'(?:重量|重)[：:是]?\s*(\d+(?:\.\d+)?[吨tTkg公斤千克]*)',
    ]
    
    TIME_PATTERNS = [
        r'(?:明天|后天|今天|今晚|明早|下午|上午|晚上)[\d点时:：]*(?:前|后)?',
        r'\d{1,2}[月/.-]\d{1,2}[日号]?\s*\d{0,2}[点时:：]?\d{0,2}',
        r'(?:周[一二三四五六日天]|下周[一二三四五六日天]?)',
        r'\d{1,2}[点时:：]\d{0,2}(?:分)?',
    ]
    
    def parse(self, text: str) -> DispatchInfo:
        """使用正则表达式解析"""
        origin = self._extract_first(text, self.ADDRESS_PATTERNS[0])
        destination = self._extract_first(text, self.ADDRESS_PATTERNS[1])
        cargo = self._extract_first(text, self.CARGO_PATTERNS[0])
        if not cargo:
            cargo = self._extract_first(text, self.CARGO_PATTERNS[1])
        
        weight = None
        for pattern in self.WEIGHT_PATTERNS:
            match = re.search(pattern, text)
            if match:
                weight = match.group(0)
                break
        
        time_str = None
        for pattern in self.TIME_PATTERNS:
            match = re.search(pattern, text)
            if match:
                time_str = match.group(0)
                break
        
        filled = sum(1 for x in [origin, destination, cargo, weight, time_str] if x)
        confidence = min(0.3 + filled * 0.1, 0.7)
        
        return DispatchInfo(
            origin=origin,
            destination=destination,
            cargo=cargo,
            weight=weight,
            time=time_str,
            confidence=confidence
        )
    
    def _extract_first(self, text: str, pattern: str) -> Optional[str]:
        """提取第一个匹配"""
        match = re.search(pattern, text)
        if match:
            return match.group(1).strip() if match.lastindex else match.group(0).strip()
        return None


class DispatchParser:
    """
    调度信息解析器
    
    使用 qwen3-max 进行结构化抽取，失败时使用正则兜底
    """
    
    def __init__(self):
        self.settings = get_settings()
        self.model = self.settings.llm.text_model
        self.regex_parser = RegexFallbackParser()
        self.max_retries = self.settings.parser.max_retries
        
        # 设置 API Key
        if HAS_DASHSCOPE and self.settings.dashscope_api_key:
            dashscope.api_key = self.settings.dashscope_api_key
    
    async def parse(self, message: str) -> DispatchInfo:
        """解析调度消息"""
        logger.info(f"开始解析消息: {message[:50]}...")
        
        if not HAS_DASHSCOPE or not self.settings.dashscope_api_key:
            logger.warning("DashScope 不可用，使用正则解析")
            return self.regex_parser.parse(message)
        
        for attempt in range(self.max_retries + 1):
            info = await self._parse_with_llm(message)
            
            if info is not None:
                logger.info(f"LLM 解析成功 (尝试 {attempt + 1})")
                return info
            
            logger.warning(f"LLM 解析失败 (尝试 {attempt + 1}/{self.max_retries + 1})")
        
        logger.info("使用正则表达式 fallback")
        return self.regex_parser.parse(message)
    
    async def _parse_with_llm(self, message: str) -> Optional[DispatchInfo]:
        """使用 LLM 解析"""
        prompt = EXTRACTION_PROMPT.format(message=message)
        
        try:
            response = Generation.call(
                model=self.model,
                prompt=prompt,
                result_format='message',
            )
            
            if response.status_code != 200:
                logger.error(f"LLM 调用失败: {response.code} - {response.message}")
                return None
            
            content = response.output.text
            if hasattr(response.output, 'choices') and response.output.choices:
                content = response.output.choices[0].message.content
            
            return self._parse_llm_response(content)
            
        except Exception as e:
            logger.exception(f"LLM 解析异常: {e}")
            return None
    
    def _parse_llm_response(self, response: str) -> Optional[DispatchInfo]:
        """解析 LLM 响应"""
        try:
            json_str = self._extract_json(response)
            
            if not json_str:
                logger.warning(f"无法从响应中提取 JSON: {response[:100]}")
                return None
            
            data = json.loads(json_str)
            
            # 字段映射
            field_mapping = {
                "起点": "origin",
                "装货地址": "origin",
                "出发地": "origin",
                "终点": "destination",
                "卸货地址": "destination",
                "目的地": "destination",
                "货物": "cargo",
                "货品": "cargo",
                "重量": "weight",
                "时间": "time",
            }
            
            normalized = {}
            for key, value in data.items():
                mapped_key = field_mapping.get(key, key)
                if mapped_key in ["origin", "destination", "cargo", "weight", "time"]:
                    if value and str(value).lower() not in ["null", "none", "无", "未提及", "未知"]:
                        normalized[mapped_key] = str(value).strip()
            
            # 计算置信度
            confidence = data.get("confidence", 0.8)
            if not isinstance(confidence, (int, float)):
                filled = sum(1 for k in ["origin", "destination", "cargo", "weight", "time"] 
                            if normalized.get(k))
                confidence = 0.5 + filled * 0.1
            
            info = DispatchInfo(
                origin=normalized.get("origin"),
                destination=normalized.get("destination"),
                cargo=normalized.get("cargo"),
                weight=normalized.get("weight"),
                time=normalized.get("time"),
                confidence=float(confidence)
            )
            
            return info
            
        except json.JSONDecodeError as e:
            logger.warning(f"JSON 解析失败: {e}")
            return None
        except Exception as e:
            logger.error(f"解析 LLM 响应失败: {e}")
            return None
    
    def _extract_json(self, text: str) -> Optional[str]:
        """从文本中提取 JSON 字符串"""
        text = text.strip()
        if text.startswith("{") and text.endswith("}"):
            return text
        
        # 代码块
        code_block_pattern = r'```(?:json)?\s*([\s\S]*?)\s*```'
        match = re.search(code_block_pattern, text)
        if match:
            return match.group(1).strip()
        
        # JSON 对象
        brace_pattern = r'\{[^{}]*\}'
        match = re.search(brace_pattern, text)
        if match:
            return match.group(0)
        
        # 嵌套 JSON
        nested_pattern = r'\{(?:[^{}]|\{[^{}]*\})*\}'
        match = re.search(nested_pattern, text)
        if match:
            return match.group(0)
        
        return None


async def parse_dispatch_message(message: str) -> DispatchInfo:
    """解析调度消息的便捷函数"""
    parser = DispatchParser()
    return await parser.parse(message)

