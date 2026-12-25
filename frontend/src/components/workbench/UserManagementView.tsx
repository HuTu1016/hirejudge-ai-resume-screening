import * as React from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, Pencil, Plus, Shield, Trash2, UserCheck, UserX } from 'lucide-react'
import { createUser, deleteUser, fetchUsers, updateUser } from '@/api/hirejudge'
import { useWorkbenchStore } from '@/stores/workbench-store'
import type { SystemRole, UserItem } from '@/types/hirejudge'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Button } from '@/components/ui/button'

const ROLE_LABELS: Record<SystemRole, { label: string; desc: string }> = {
  admin: { label: '系统管理员', desc: '全平台权限、工作台授权、账号配置、安全词库与审计' },
  hr: { label: '招聘 HR', desc: '智能工作 + 智筛招聘全权限（岗位管理、简历筛选、约面与人才库）' },
  interviewer: { label: '业务面试官', desc: '智能工作 + 已分配招聘岗位候选人查看、出题与面评' },
  approver: { label: '审批主管', desc: '智能工作 + 负责岗位漏斗与专职 Offer 审批/驳回' },
  member: { label: '普通成员', desc: '仅使用「智能工作」默认工作台与通用企业知识库（不可访问招聘数据）' },
}

/** 系统管理员专属：企业五角色账号与工作台权限管理视图 */
export function UserManagementView() {
  const queryClient = useQueryClient()
  const { role, viewEpoch, currentUser, showToast } = useWorkbenchStore()
  const ctx = { roleMode: role, viewEpoch }

  const usersQuery = useQuery({
    queryKey: ['users', viewEpoch],
    queryFn: ({ signal }) => fetchUsers({ ...ctx, signal }),
  })

  const [dialogOpen, setDialogOpen] = React.useState(false)
  const [editing, setEditing] = React.useState<UserItem | null>(null)
  const [username, setUsername] = React.useState('')
  const [displayName, setDisplayName] = React.useState('')
  const [department, setDepartment] = React.useState('')
  const [targetRole, setTargetRole] = React.useState<SystemRole>('interviewer')
  const [password, setPassword] = React.useState('')
  const [isActive, setIsActive] = React.useState(true)
  const [saving, setSaving] = React.useState(false)
  const [busyId, setBusyId] = React.useState<string | null>(null)
  const [errorMsg, setErrorMsg] = React.useState<string | null>(null)
  const [pendingDeleteUser, setPendingDeleteUser] = React.useState<UserItem | null>(null)

  const openCreate = () => {
    setEditing(null)
    setUsername('')
    setDisplayName('')
    setDepartment('技术研发部')
    setTargetRole('interviewer')
    setPassword('')
    setIsActive(true)
    setErrorMsg(null)
    setDialogOpen(true)
  }

  const openEdit = (u: UserItem) => {
    setEditing(u)
    setUsername(u.username)
    setDisplayName(u.displayName)
    setDepartment(u.department)
    setTargetRole(u.role)
    setPassword('')
    setIsActive(u.isActive)
    setErrorMsg(null)
    setDialogOpen(true)
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setErrorMsg(null)
    if (!editing && username.trim().length < 2) {
      setErrorMsg('账号名至少 2 个字符')
      return
    }
    if (!displayName.trim()) {
      setErrorMsg('请输入用户姓名')
      return
    }
    if (!editing && password.length < 6) {
      setErrorMsg('初始密码至少 6 位')
      return
    }
    if (editing && password && password.length < 6) {
      setErrorMsg('重置密码至少 6 位')
      return
    }

    setSaving(true)
    try {
      if (editing) {
        await updateUser(
          editing.id,
          {
            displayName: displayName.trim(),
            department: department.trim() || '综合业务部',
            role: targetRole,
            isActive,
            ...(password ? { password } : {}),
          },
          ctx
        )
        showToast(`已更新账号「${displayName.trim()}」`)
      } else {
        await createUser(
          {
            username: username.trim(),
            password,
            displayName: displayName.trim(),
            department: department.trim() || '综合业务部',
            role: targetRole,
          },
          ctx
        )
        showToast(`已新增账号「${displayName.trim()}」`)
      }
      await queryClient.invalidateQueries({ queryKey: ['users'] })
      setDialogOpen(false)
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : '操作失败')
    } finally {
      setSaving(false)
    }
  }

  const handleToggleActive = async (u: UserItem) => {
    if (busyId) return
    setBusyId(u.id)
    try {
      await updateUser(u.id, { isActive: !u.isActive }, ctx)
      await queryClient.invalidateQueries({ queryKey: ['users'] })
      showToast(u.isActive ? `已停用账号「${u.displayName}」` : `已重新启用账号「${u.displayName}」`)
    } catch (err) {
      showToast(err instanceof Error ? err.message : '状态切换失败')
    } finally {
      setBusyId(null)
    }
  }

  const handleConfirmDelete = async () => {
    if (!pendingDeleteUser || busyId) return
    const target = pendingDeleteUser
    setBusyId(target.id)
    try {
      await deleteUser(target.id, ctx)
      await queryClient.invalidateQueries({ queryKey: ['users'] })
      setPendingDeleteUser(null)
      showToast(`已删除账号「${target.displayName}」`)
    } catch (err) {
      showToast(err instanceof Error ? err.message : '删除失败')
    } finally {
      setBusyId(null)
    }
  }

  const users = usersQuery.data ?? []

  return (
    <div className="min-w-0 flex-1 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#e4e5e9] bg-[#fafafa] px-4 py-3">
        <div className="flex items-center gap-2.5 text-xs text-[#52525b]">
          <Shield size={15} className="text-[#18181b]" aria-hidden />
          <span>
            共 <strong className="text-[#18181b]">{users.length}</strong> 个企业账号；面试官与审批主管的岗位可见范围可在「岗位与候选人 → 编辑岗位」中按需分配。
          </span>
        </div>
        <button
          type="button"
          onClick={openCreate}
          className="inline-flex min-h-[34px] items-center gap-1.5 rounded-lg !bg-[#18181b] px-3.5 text-[12.5px] font-medium !text-white transition-colors hover:!bg-[#27272a]"
        >
          <Plus size={14} aria-hidden />
          <span>新增账号</span>
        </button>
      </div>

      <section className="panel">
        <div className="table-scroll">
          <table className="cw-table is-compact w-full table-fixed">
            <colgroup>
              <col style={{ width: '24%' }} />
              <col style={{ width: '15%' }} />
              <col style={{ width: '16%' }} />
              <col style={{ width: '11%' }} />
              <col style={{ width: '18%' }} />
              <col style={{ width: '16%' }} />
            </colgroup>
            <thead>
              <tr>
                <th>姓名 / 账号</th>
                <th>所属部门</th>
                <th>系统角色</th>
                <th>状态</th>
                <th>最近登录</th>
                <th className="cw-th-right">操作</th>
              </tr>
            </thead>
            <tbody>
              {usersQuery.isLoading ? (
                <tr>
                  <td colSpan={6} className="empty">
                    正在加载账号列表…
                  </td>
                </tr>
              ) : users.length === 0 ? (
                <tr>
                  <td colSpan={6} className="empty">
                    暂无账号记录
                  </td>
                </tr>
              ) : (
                users.map((u) => {
                  const isSelf = currentUser?.id === u.id
                  const roleMeta = ROLE_LABELS[u.role]
                  return (
                    <tr key={u.id}>
                      <td className="cw-cell-ellipsis">
                        <strong className="block truncate">
                          {u.displayName}
                          {isSelf && (
                            <span className="ml-1.5 rounded bg-[#f4f4f5] px-1.5 py-0.5 text-[10px] font-medium text-[#52525b]">
                              当前登录
                            </span>
                          )}
                        </strong>
                        <small className="truncate font-mono">{u.username}</small>
                      </td>
                      <td className="cw-cell-ellipsis">{u.department || '—'}</td>
                      <td>
                        <span
                          className="inline-flex rounded-md border border-[#e4e5e9] bg-[#fafafa] px-2 py-0.5 text-[11.5px] font-medium text-[#27272a]"
                          title={roleMeta.desc}
                        >
                          {roleMeta.label}
                        </span>
                      </td>
                      <td>
                        <span
                          className={
                            u.isActive
                              ? 'inline-flex items-center gap-1 text-xs font-medium text-[#15803d]'
                              : 'inline-flex items-center gap-1 text-xs text-[#71717a]'
                          }
                        >
                          {u.isActive ? '启用中' : '已停用'}
                        </span>
                      </td>
                      <td className="cw-cell-ellipsis font-mono text-[11.5px] text-[#71717a]">
                        {u.lastLoginAt ? u.lastLoginAt.slice(0, 19).replace('T', ' ') : '尚未登录'}
                      </td>
                      <td className="cw-td-right">
                        <div className="inline-flex items-center justify-end gap-1.5">
                          <button
                            type="button"
                            className="cw-job-icon-btn"
                            title="编辑账号与密码"
                            aria-label={`编辑 ${u.displayName}`}
                            onClick={() => openEdit(u)}
                          >
                            <Pencil size={13} aria-hidden />
                          </button>
                          {!isSelf && (
                            <>
                              <button
                                type="button"
                                disabled={busyId === u.id}
                                className="cw-job-icon-btn"
                                title={u.isActive ? '停用账号' : '启用账号'}
                                aria-label={u.isActive ? `停用 ${u.displayName}` : `启用 ${u.displayName}`}
                                onClick={() => void handleToggleActive(u)}
                              >
                                {u.isActive ? <UserX size={13} aria-hidden /> : <UserCheck size={13} aria-hidden />}
                              </button>
                              <button
                                type="button"
                                disabled={busyId === u.id}
                                className="cw-job-icon-btn is-danger"
                                title="删除账号"
                                aria-label={`删除 ${u.displayName}`}
                                onClick={() => setPendingDeleteUser(u)}
                              >
                                <Trash2 size={13} aria-hidden />
                              </button>
                            </>
                          )}
                        </div>
                      </td>
                    </tr>
                  )
                })
              )}
            </tbody>
          </table>
        </div>
      </section>

      <Dialog open={dialogOpen} onOpenChange={setDialogOpen}>
        <DialogContent className="max-w-[460px]">
          <DialogHeader>
            <DialogTitle>{editing ? `编辑账号：${editing.username}` : '新增企业账号'}</DialogTitle>
            <DialogDescription>
              所有角色统一通过同一登录页进入，系统按角色自动分配操作权限与岗位数据可见范围。
            </DialogDescription>
          </DialogHeader>

          <form onSubmit={handleSubmit} className="space-y-3.5">
            {errorMsg && (
              <div
                role="alert"
                className="flex items-start gap-2 rounded-xl border border-[#fecaca] bg-[#fef2f2] px-3 py-2 text-xs text-[#b91c1c]"
              >
                <AlertTriangle size={14} className="mt-0.5 shrink-0" aria-hidden />
                <span>{errorMsg}</span>
              </div>
            )}

            {!editing && (
              <div>
                <label htmlFor="u-username" className="mb-1 block text-xs font-medium text-[#3f3f46]">
                  登录账号
                </label>
                <input
                  id="u-username"
                  type="text"
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  placeholder="例如：zhangsan 或 interviewer_java"
                  className="apple-input min-h-[38px] w-full px-3 text-xs"
                />
              </div>
            )}

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label htmlFor="u-name" className="mb-1 block text-xs font-medium text-[#3f3f46]">
                  姓名 / 展示名
                </label>
                <input
                  id="u-name"
                  type="text"
                  value={displayName}
                  onChange={(e) => setDisplayName(e.target.value)}
                  placeholder="例如：王架构师"
                  className="apple-input min-h-[38px] w-full px-3 text-xs"
                />
              </div>
              <div>
                <label htmlFor="u-dept" className="mb-1 block text-xs font-medium text-[#3f3f46]">
                  所属部门
                </label>
                <input
                  id="u-dept"
                  type="text"
                  value={department}
                  onChange={(e) => setDepartment(e.target.value)}
                  placeholder="例如：技术研发部"
                  className="apple-input min-h-[38px] w-full px-3 text-xs"
                />
              </div>
            </div>

            <div>
              <label htmlFor="u-role" className="mb-1 block text-xs font-medium text-[#3f3f46]">
                系统角色
              </label>
              <select
                id="u-role"
                value={targetRole}
                disabled={Boolean(editing && currentUser?.id === editing.id)}
                onChange={(e) => setTargetRole(e.target.value as SystemRole)}
                className="apple-input min-h-[38px] w-full px-3 text-xs"
              >
                {(Object.entries(ROLE_LABELS) as Array<[SystemRole, { label: string; desc: string }]>).map(
                  ([key, meta]) => (
                    <option key={key} value={key}>
                      {meta.label} — {meta.desc}
                    </option>
                  )
                )}
              </select>
            </div>

            <div>
              <label htmlFor="u-password" className="mb-1 block text-xs font-medium text-[#3f3f46]">
                {editing ? '重置登录密码（留空则不修改）' : '初始登录密码（至少 6 位）'}
              </label>
              <input
                id="u-password"
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder={editing ? '留空保持原密码不变' : '请输入初始密码'}
                className="apple-input min-h-[38px] w-full px-3 text-xs"
              />
            </div>

            <DialogFooter className="pt-2">
              <Button type="button" variant="ghost" onClick={() => setDialogOpen(false)}>
                取消
              </Button>
              <Button
                type="submit"
                variant="primary"
                loading={saving}
                className="!bg-[#18181b] !text-white hover:!bg-[#27272a]"
              >
                {editing ? '保存修改' : '确认创建'}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      <Dialog
        open={Boolean(pendingDeleteUser)}
        onOpenChange={(open) => {
          if (!open && !busyId) setPendingDeleteUser(null)
        }}
      >
        <DialogContent className="max-w-[420px]">
          <DialogHeader>
            <DialogTitle>确认删除企业账号</DialogTitle>
            <DialogDescription>
              此操作不可撤销。若该同事仅暂时离岗，建议点击「停用账号」以保留历史协作关联。
            </DialogDescription>
          </DialogHeader>
          {pendingDeleteUser && (
            <div className="rounded-xl border border-[#eceef1] bg-[#fafafa] px-3.5 py-2.5 text-xs text-[#3f3f46]">
              <div>
                账号：<strong className="text-[#18181b]">{pendingDeleteUser.displayName}</strong>（
                <span className="font-mono">{pendingDeleteUser.username}</span>）
              </div>
              <div className="mt-1 text-[#71717a]">
                删除后将立即撤销其登录态并解除已分配岗位的协作授权；系统审计日志不受影响。
              </div>
            </div>
          )}
          <DialogFooter className="gap-2 pt-1">
            <Button type="button" variant="ghost" disabled={Boolean(busyId)} onClick={() => setPendingDeleteUser(null)}>
              取消
            </Button>
            <Button
              type="button"
              variant="danger"
              loading={Boolean(pendingDeleteUser && busyId === pendingDeleteUser.id)}
              onClick={() => void handleConfirmDelete()}
            >
              确认永久删除
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}
