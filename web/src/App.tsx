/**
 * 微信派单系统 - 任务看板
 * 
 * 三列看板：新建 | 待确认 | 已通知司机
 */
import { useState, useEffect, useCallback } from 'react';
import { RefreshCw, Truck, Clock, AlertCircle, CheckCircle, User, Package } from 'lucide-react';
import { fetchTasks, fetchStats, fetchAgents } from './api';
import type { Task, Stats, Agent, StatusType } from './types';
import { STATUS_CONFIG } from './types';

// 刷新间隔（毫秒）
const REFRESH_INTERVAL = 5000;

function App() {
  const [tasks, setTasks] = useState<Task[]>([]);
  const [stats, setStats] = useState<Stats | null>(null);
  const [agents, setAgents] = useState<Agent[]>([]);
  const [loading, setLoading] = useState(true);
  const [lastUpdate, setLastUpdate] = useState<Date>(new Date());

  const loadData = useCallback(async () => {
    try {
      const [tasksData, statsData, agentsData] = await Promise.all([
        fetchTasks(),
        fetchStats(),
        fetchAgents(),
      ]);
      setTasks(tasksData);
      setStats(statsData);
      setAgents(agentsData);
      setLastUpdate(new Date());
    } catch (err) {
      console.error('加载数据失败:', err);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadData();
    const interval = setInterval(loadData, REFRESH_INTERVAL);
    return () => clearInterval(interval);
  }, [loadData]);

  // 按状态分组任务
  const tasksByStatus = {
    '新建': tasks.filter(t => t.status === '新建'),
    '待确认': tasks.filter(t => t.status === '待确认'),
    '已通知司机': tasks.filter(t => t.status === '已通知司机'),
  };

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-slate-900">
        <div className="text-xl text-gray-400 flex items-center gap-3">
          <RefreshCw className="w-6 h-6 animate-spin" />
          加载中...
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-slate-900 text-gray-100">
      {/* 顶部导航 */}
      <header className="bg-slate-800 border-b border-slate-700 px-6 py-4">
        <div className="flex items-center justify-between">
          <div>
            <h1 className="text-2xl font-bold text-white flex items-center gap-3">
              <Truck className="w-7 h-7 text-blue-400" />
              微信派单系统 - 任务看板
            </h1>
            <p className="text-sm text-gray-400 mt-1">
              Computer Use 模式：视觉截图 → 规划决策 → 动作执行
            </p>
          </div>
          <div className="flex items-center gap-6">
            {/* Agent 状态 */}
            <div className="flex items-center gap-2">
              <span className="text-sm text-gray-400">Agent:</span>
              {agents.length > 0 ? (
                <span className="flex items-center gap-1.5 text-green-400">
                  <span className="w-2 h-2 bg-green-400 rounded-full animate-pulse" />
                  {agents.length} 在线
                </span>
              ) : (
                <span className="flex items-center gap-1.5 text-red-400">
                  <span className="w-2 h-2 bg-red-400 rounded-full" />
                  离线
                </span>
              )}
            </div>
            {/* 刷新时间 */}
            <div className="text-sm text-gray-500">
              更新于 {lastUpdate.toLocaleTimeString('zh-CN')}
            </div>
            {/* 刷新按钮 */}
            <button
              onClick={loadData}
              className="p-2 hover:bg-slate-700 rounded-lg transition-colors"
              title="刷新"
            >
              <RefreshCw className="w-5 h-5 text-gray-400" />
            </button>
          </div>
        </div>
      </header>

      {/* 统计卡片 */}
      <div className="px-6 py-4">
        <div className="grid grid-cols-5 gap-4">
          <StatCard
            title="总任务"
            value={stats?.total || 0}
            icon={<Package className="w-5 h-5" />}
            color="blue"
          />
          <StatCard
            title="今日新增"
            value={stats?.today || 0}
            icon={<Clock className="w-5 h-5" />}
            color="purple"
          />
          <StatCard
            title="新建"
            value={stats?.by_status?.['新建'] || 0}
            icon={<AlertCircle className="w-5 h-5" />}
            color="blue"
          />
          <StatCard
            title="待确认"
            value={stats?.by_status?.['待确认'] || 0}
            icon={<Clock className="w-5 h-5" />}
            color="yellow"
          />
          <StatCard
            title="已通知司机"
            value={stats?.by_status?.['已通知司机'] || 0}
            icon={<CheckCircle className="w-5 h-5" />}
            color="green"
          />
        </div>
      </div>

      {/* 三列看板 */}
      <div className="px-6 pb-6">
        <div className="grid grid-cols-3 gap-6 h-[calc(100vh-240px)]">
          <KanbanColumn
            title="新建"
            status="新建"
            tasks={tasksByStatus['新建']}
            color="#3b82f6"
          />
          <KanbanColumn
            title="待确认"
            status="待确认"
            tasks={tasksByStatus['待确认']}
            color="#eab308"
          />
          <KanbanColumn
            title="已通知司机"
            status="已通知司机"
            tasks={tasksByStatus['已通知司机']}
            color="#22c55e"
          />
        </div>
      </div>
    </div>
  );
}

// 统计卡片组件
function StatCard({
  title,
  value,
  icon,
  color,
}: {
  title: string;
  value: number;
  icon: React.ReactNode;
  color: 'blue' | 'green' | 'yellow' | 'purple' | 'orange';
}) {
  const colorMap = {
    blue: 'from-blue-500/20 to-blue-600/10 border-blue-500/30 text-blue-400',
    green: 'from-green-500/20 to-green-600/10 border-green-500/30 text-green-400',
    yellow: 'from-yellow-500/20 to-yellow-600/10 border-yellow-500/30 text-yellow-400',
    purple: 'from-purple-500/20 to-purple-600/10 border-purple-500/30 text-purple-400',
    orange: 'from-orange-500/20 to-orange-600/10 border-orange-500/30 text-orange-400',
  };

  return (
    <div className={`bg-gradient-to-br ${colorMap[color]} border rounded-xl p-4`}>
      <div className="flex items-center justify-between">
        <div>
          <div className="text-sm text-gray-400 mb-1">{title}</div>
          <div className="text-3xl font-bold text-white">{value}</div>
        </div>
        <div className={colorMap[color].split(' ').pop()}>
          {icon}
        </div>
      </div>
    </div>
  );
}

// 看板列组件
function KanbanColumn({
  title,
  status,
  tasks,
  color,
}: {
  title: string;
  status: StatusType;
  tasks: Task[];
  color: string;
}) {
  return (
    <div className="bg-slate-800/50 rounded-xl border border-slate-700 flex flex-col">
      {/* 列标题 */}
      <div
        className="px-4 py-3 border-b border-slate-700 flex items-center justify-between"
        style={{ borderLeftColor: color, borderLeftWidth: 3 }}
      >
        <div className="flex items-center gap-2">
          <span className="font-semibold text-white">{title}</span>
          <span
            className="px-2 py-0.5 rounded-full text-xs font-medium"
            style={{ backgroundColor: `${color}20`, color }}
          >
            {tasks.length}
          </span>
        </div>
      </div>

      {/* 任务列表 */}
      <div className="flex-1 overflow-y-auto p-3 space-y-3">
        {tasks.length === 0 ? (
          <div className="text-center text-gray-500 py-8">暂无任务</div>
        ) : (
          tasks.map(task => (
            <TaskCard key={task.task_id} task={task} />
          ))
        )}
      </div>
    </div>
  );
}

// 任务卡片组件
function TaskCard({ task }: { task: Task }) {
  const statusConfig = STATUS_CONFIG[task.status] || STATUS_CONFIG['新建'];
  const createdAt = new Date(task.created_at);

  return (
    <div className="bg-slate-700/50 rounded-lg p-4 border border-slate-600 hover:border-slate-500 transition-colors">
      {/* 任务号和状态 */}
      <div className="flex items-center justify-between mb-3">
        <span className="font-mono text-sm font-semibold text-blue-400">
          {task.task_id}
        </span>
        <span
          className="px-2 py-0.5 rounded text-xs font-medium"
          style={{ backgroundColor: statusConfig.bgColor, color: statusConfig.color }}
        >
          {statusConfig.label}
        </span>
      </div>

      {/* 任务信息 */}
      <div className="space-y-2 text-sm">
        {task.origin && (
          <div className="flex items-start gap-2">
            <span className="text-gray-500 shrink-0">起点:</span>
            <span className="text-gray-300">{task.origin}</span>
          </div>
        )}
        {task.destination && (
          <div className="flex items-start gap-2">
            <span className="text-gray-500 shrink-0">终点:</span>
            <span className="text-gray-300">{task.destination}</span>
          </div>
        )}
        {task.cargo && (
          <div className="flex items-start gap-2">
            <span className="text-gray-500 shrink-0">货物:</span>
            <span className="text-gray-300">{task.cargo}</span>
          </div>
        )}
        {task.weight && (
          <div className="flex items-start gap-2">
            <span className="text-gray-500 shrink-0">重量:</span>
            <span className="text-gray-300">{task.weight}</span>
          </div>
        )}
        {task.time && (
          <div className="flex items-start gap-2">
            <span className="text-gray-500 shrink-0">时间:</span>
            <span className="text-gray-300">{task.time}</span>
          </div>
        )}
      </div>

      {/* 底部信息 */}
      <div className="mt-3 pt-3 border-t border-slate-600 flex items-center justify-between text-xs text-gray-500">
        <div className="flex items-center gap-1">
          <User className="w-3 h-3" />
          {task.sender || '未知'}
        </div>
        <div>
          {createdAt.toLocaleString('zh-CN', {
            month: 'numeric',
            day: 'numeric',
            hour: '2-digit',
            minute: '2-digit',
          })}
        </div>
      </div>

      {/* 置信度指示 */}
      {task.confidence < 0.6 && (
        <div className="mt-2 flex items-center gap-1 text-xs text-orange-400">
          <AlertCircle className="w-3 h-3" />
          低置信度 ({(task.confidence * 100).toFixed(0)}%)
        </div>
      )}
    </div>
  );
}

export default App;
