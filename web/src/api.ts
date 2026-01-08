/**
 * API 调用
 */
import type { Task, Event, Agent, Stats } from './types';

const API_BASE = '/api';

export async function fetchTasks(status?: string): Promise<Task[]> {
  const url = status ? `${API_BASE}/tasks?status=${encodeURIComponent(status)}` : `${API_BASE}/tasks`;
  const response = await fetch(url);
  if (!response.ok) throw new Error('获取任务列表失败');
  const data = await response.json();
  return data.tasks;
}

export async function fetchTask(taskId: string): Promise<Task> {
  const response = await fetch(`${API_BASE}/tasks/${taskId}`);
  if (!response.ok) throw new Error('获取任务详情失败');
  return response.json();
}

export async function fetchTaskEvents(taskId: string): Promise<Event[]> {
  const response = await fetch(`${API_BASE}/tasks/${taskId}/events`);
  if (!response.ok) throw new Error('获取任务事件失败');
  const data = await response.json();
  return data.events;
}

export async function updateTaskStatus(taskId: string, status: string): Promise<void> {
  const response = await fetch(`${API_BASE}/tasks/${taskId}/status`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ status }),
  });
  if (!response.ok) throw new Error('更新任务状态失败');
}

export async function fetchEvents(limit: number = 50): Promise<Event[]> {
  const response = await fetch(`${API_BASE}/events?limit=${limit}`);
  if (!response.ok) throw new Error('获取事件列表失败');
  const data = await response.json();
  return data.events;
}

export async function fetchStats(): Promise<Stats> {
  const response = await fetch(`${API_BASE}/stats`);
  if (!response.ok) throw new Error('获取统计数据失败');
  return response.json();
}

export async function fetchAgents(): Promise<Agent[]> {
  const response = await fetch(`${API_BASE}/agents`);
  if (!response.ok) throw new Error('获取Agent列表失败');
  const data = await response.json();
  return data.agents;
}

export async function healthCheck(): Promise<boolean> {
  try {
    const response = await fetch(`${API_BASE}/health`);
    return response.ok;
  } catch {
    return false;
  }
}

