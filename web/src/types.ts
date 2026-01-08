/**
 * 类型定义
 */

export interface Task {
  task_id: string;
  origin: string | null;
  destination: string | null;
  cargo: string | null;
  weight: string | null;
  time: string | null;
  status: StatusType;
  confidence: number;
  question_count: number;
  raw_message: string | null;
  sender: string | null;
  chat_name: string | null;
  created_at: string;
  updated_at: string;
}

export interface Event {
  event_id: string;
  task_id: string;
  event_type: string;
  payload: string | null;
  created_at: string;
}

export interface Agent {
  agent_id: string;
  version: string;
  connected_at: string;
  last_heartbeat: string;
  capabilities: {
    has_uia: boolean;
    has_pywinauto: boolean;
    wechat_running: boolean;
    can_screenshot: boolean;
  };
  current_chat: string | null;
}

export interface Stats {
  total: number;
  by_status: Record<string, number>;
  today: number;
}

export type StatusType = '新建' | '待确认' | '已通知司机' | '已完成' | '失败' | '需人工';

export const STATUS_CONFIG: Record<StatusType, { label: string; color: string; bgColor: string }> = {
  '新建': { label: '新建', color: '#3b82f6', bgColor: 'rgba(59, 130, 246, 0.15)' },
  '待确认': { label: '待确认', color: '#eab308', bgColor: 'rgba(234, 179, 8, 0.15)' },
  '已通知司机': { label: '已通知司机', color: '#22c55e', bgColor: 'rgba(34, 197, 94, 0.15)' },
  '已完成': { label: '已完成', color: '#10b981', bgColor: 'rgba(16, 185, 129, 0.15)' },
  '失败': { label: '失败', color: '#ef4444', bgColor: 'rgba(239, 68, 68, 0.15)' },
  '需人工': { label: '需人工', color: '#f97316', bgColor: 'rgba(249, 115, 22, 0.15)' },
};

