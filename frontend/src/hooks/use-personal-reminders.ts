import * as React from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ackPersonalTodoReminder, fetchPersonalOverview, updatePersonalProfile } from '@/api/personal'
import { useWorkbenchStore } from '@/stores/workbench-store'
import type { PersonalTodoItem } from '@/types/personal'

export type DesktopNotifyPermission = 'supported_default' | 'granted' | 'denied' | 'unsupported'

function readNotificationPermission(): DesktopNotifyPermission {
  if (typeof window === 'undefined' || !('Notification' in window)) {
    return 'unsupported'
  }
  if (Notification.permission === 'granted') return 'granted'
  if (Notification.permission === 'denied') return 'denied'
  return 'supported_default'
}

/**
 * 个人待办「特定时间」提醒引擎（V1 纯站内浮升 + 浏览器桌面通知）：
 * - 仅在 activeWorkbench === 'grj' 且已登录 admin 时以 30s 轻量轮询；
 * - 绝不在首次加载时突兀弹权限框，仅由用户主动点击按钮调用 requestDesktopPermission；
 * - 同一条到期提醒按 (id + snoozedUntil/remindAt) 去重，避免重复轰炸。
 */
export function usePersonalReminders(enabled: boolean) {
  const queryClient = useQueryClient()
  const { role, viewEpoch, showToast } = useWorkbenchStore()
  const [permission, setPermission] = React.useState<DesktopNotifyPermission>(readNotificationPermission)
  const notifiedKeysRef = React.useRef<Set<string>>(new Set())

  const overviewQuery = useQuery({
    queryKey: ['personalOverview', viewEpoch],
    enabled,
    refetchInterval: enabled ? 30_000 : false,
    queryFn: ({ signal }) => fetchPersonalOverview({ roleMode: role, viewEpoch, signal }),
  })

  const dueReminders: PersonalTodoItem[] = overviewQuery.data?.dueReminders ?? []

  React.useEffect(() => {
    if (!enabled || dueReminders.length === 0) return
    if (permission !== 'granted' || typeof window === 'undefined' || !('Notification' in window)) {
      return
    }
    for (const todo of dueReminders) {
      const dedupeKey = `${todo.id}:${todo.snoozedUntil ?? todo.remindAt ?? ''}`
      if (notifiedKeysRef.current.has(dedupeKey)) continue
      notifiedKeysRef.current.add(dedupeKey)
      try {
        const n = new Notification('高瑞杰的工作台 · 特定时间提醒', {
          body: todo.title + (todo.goalTitle ? `（目标：${todo.goalTitle}）` : ''),
          tag: `grj-todo-${todo.id}`,
        })
        n.onclick = () => {
          window.focus()
          n.close()
        }
      } catch {
        // 忽略受限环境通知构造失败，站内提醒条仍完整可见
      }
    }
  }, [enabled, dueReminders, permission])

  const requestDesktopPermission = React.useCallback(async () => {
    if (typeof window === 'undefined' || !('Notification' in window)) {
      setPermission('unsupported')
      showToast('当前浏览器不支持系统桌面通知，站内到期提醒仍会正常弹出')
      return
    }
    try {
      const result = await Notification.requestPermission()
      const mapped: DesktopNotifyPermission =
        result === 'granted' ? 'granted' : result === 'denied' ? 'denied' : 'supported_default'
      setPermission(mapped)
      if (mapped === 'granted') {
        void updatePersonalProfile(
          { prefs: { desktopNotifyEnabled: true } },
          { roleMode: role, viewEpoch }
        ).catch(() => {})
        showToast('已开启浏览器桌面提醒，特定时间待办到点会自动弹出系统通知')
      } else if (mapped === 'denied') {
        showToast('浏览器通知权限已被拒绝，可在地址栏左侧图标中重新允许；站内提醒不受影响')
      }
    } catch {
      showToast('请求浏览器通知权限失败，站内到期提醒仍正常工作')
    }
  }, [role, viewEpoch, showToast])

  const handleAckReminder = React.useCallback(
    async (todoId: string, action: 'ack' | 'snooze_15m' | 'snooze_1h' | 'done') => {
      try {
        await ackPersonalTodoReminder(todoId, action, { roleMode: role, viewEpoch })
        await Promise.all([
          queryClient.invalidateQueries({ queryKey: ['personalOverview'] }),
          queryClient.invalidateQueries({ queryKey: ['personalTodos'] }),
          queryClient.invalidateQueries({ queryKey: ['personalGoals'] }),
        ])
        const msgMap = {
          ack: '已确认提醒',
          snooze_15m: '已推迟 15 分钟后再提醒',
          snooze_1h: '已推迟 1 小时后再提醒',
          done: '已完成该待办事项',
        }
        showToast(msgMap[action])
      } catch (err) {
        showToast(err instanceof Error ? err.message : '处理提醒失败')
      }
    },
    [queryClient, role, viewEpoch, showToast]
  )

  return {
    overview: overviewQuery.data ?? null,
    loading: overviewQuery.isLoading,
    dueReminders,
    permission,
    requestDesktopPermission,
    handleAckReminder,
  }
}
