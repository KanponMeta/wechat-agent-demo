#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
测试消息样例

用于验证触发规则和解析逻辑
"""

# 触发规则测试消息
TRIGGER_MESSAGES = {
    # 应该触发的消息
    "should_trigger": [
        "@调度代理 调度：明早9点，装货地址北京市朝阳区XX物流园，卸货地址上海市浦东新区YY仓库，货物钢材，20吨",
        "@调度代理 调度：从广州发货到深圳，电子产品，5吨",
        "@调度代理 调度：今天下午3点，北京到天津，建材，10吨",
    ],
    
    # 不应该触发的消息（缺少 @代理号）
    "missing_mention": [
        "调度：明早9点，北京到上海，钢材，20吨",
        "帮我安排一下运输",
    ],
    
    # 不应该触发的消息（缺少关键词）
    "missing_keyword": [
        "@调度代理 明早9点，北京到上海，钢材，20吨",
        "@调度代理 帮我查询一下任务状态",
    ],
    
    # 不应该触发的消息（非客户群）
    "wrong_group": [
        "@调度代理 调度：北京到上海",  # 如果来自司机群
    ],
}

# 解析测试消息（完整信息）
PARSE_COMPLETE = [
    {
        "input": "明早9点，装货地址北京市朝阳区XX物流园，卸货地址上海市浦东新区YY仓库，货物钢材，20吨",
        "expected": {
            "origin": "北京市朝阳区XX物流园",
            "destination": "上海市浦东新区YY仓库",
            "cargo": "钢材",
            "weight": "20吨",
            "time": "明早9点",
        },
    },
    {
        "input": "从广州市白云区物流中心发货，到深圳市南山区仓库，电子产品，5吨，下午3点前到",
        "expected": {
            "origin": "广州市白云区物流中心",
            "destination": "深圳市南山区仓库",
            "cargo": "电子产品",
            "weight": "5吨",
            "time": "下午3点前",
        },
    },
]

# 解析测试消息（缺失信息）
PARSE_MISSING = [
    {
        "input": "明早9点，从北京发货，钢材，20吨",
        "missing": ["destination"],  # 缺少终点
    },
    {
        "input": "钢材20吨，送到上海",
        "missing": ["origin"],  # 缺少起点
    },
    {
        "input": "明天帮我运点货",
        "missing": ["origin", "destination"],  # 缺少起点和终点
    },
]

# 解析测试消息（低置信度）
PARSE_LOW_CONFIDENCE = [
    "帮我安排一下",
    "运输的事情麻烦处理下",
    "货物需要运送",
]


if __name__ == "__main__":
    print("测试消息样例")
    print("=" * 50)
    
    print("\n【应该触发的消息】")
    for msg in TRIGGER_MESSAGES["should_trigger"]:
        print(f"  ✓ {msg[:50]}...")
    
    print("\n【缺少 @代理号 - 不触发】")
    for msg in TRIGGER_MESSAGES["missing_mention"]:
        print(f"  ✗ {msg[:50]}...")
    
    print("\n【缺少关键词 - 不触发】")
    for msg in TRIGGER_MESSAGES["missing_keyword"]:
        print(f"  ✗ {msg[:50]}...")
    
    print("\n【完整信息 - 直接通知司机】")
    for item in PARSE_COMPLETE:
        print(f"  → {item['input'][:40]}...")
    
    print("\n【缺失信息 - 需要追问】")
    for item in PARSE_MISSING:
        print(f"  → {item['input'][:40]}... (缺: {', '.join(item['missing'])})")
    
    print("\n【低置信度 - 转人工】")
    for msg in PARSE_LOW_CONFIDENCE:
        print(f"  → {msg}")

