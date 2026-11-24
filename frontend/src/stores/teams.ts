/* 团队 store: 团队(双角色) → 任务 + 申请/邀请通知, 全量走后端 API */
import { defineStore } from 'pinia'
import { get, post, put, del } from '@/api/http'
import { teamRoleHasPerm } from '@/rbac/permissions'
import { useRbacStore } from '@/stores/rbac'

export interface TeamInfo {
  id: number
  name: string
  desc: string
  ownerUserId: number
  createdAt: string
  myRole?: string | null
  memberCount: number
  taskCount: number
  /** 系统默认团队 (Free): 自动加入, 大模型/规则集由平台管理员统一配置 */
  isSystem?: boolean
}

export interface MemberInfo {
  userId: number
  name: string
  email: string
  title: string
  dept: string
  avatarHue: number
  role: string
}

export type NoticeType = 'invite' | 'apply'

export interface TeamNotice {
  id: number
  type: NoticeType
  teamId: number
  teamName: string
  fromUserId: number
  fromUserName: string
  toUserId: number
  toUserName: string
  role: string
  status: string
  createdAt: string
}

export interface TeamDetail extends TeamInfo {
  members: MemberInfo[]
  pendingApplies: TeamNotice[]
  diagnosisPolicy?: TeamDiagnosisPolicy
}

/** 智能诊断治理: 会话保留期与配额 (默认全部关闭) */
export interface TeamDiagnosisPolicy {
  retentionEnabled: boolean
  retentionDays: number
  quotaEnabled: boolean
  maxSessionsPerUser: number
  maxDiskMbPerUser: number
}

export const DEFAULT_DIAGNOSIS_POLICY: TeamDiagnosisPolicy = {
  retentionEnabled: false,
  retentionDays: 30,
  quotaEnabled: false,
  maxSessionsPerUser: 50,
  maxDiskMbPerUser: 2048,
}

export const useTeamsStore = defineStore('teams', {
  state: () => ({
    teams: [] as TeamInfo[],
    details: {} as Record<string, TeamDetail>,
    notices: [] as TeamNotice[],        // 我的待办: 发给我的邀请 + 我审批的申请
    appliedTeamIds: [] as number[],     // 本会话我已提交的入团申请 (前端防重复提示)
    /* 顶栏团队切换器选中的团队 (跨页面共享, 刷新后保留) */
    activeTeamId: (Number(localStorage.getItem('loginsight_active_team')) || null) as number | null,
    /* 团队列表弹窗 (创建/进入/申请) */
    browserOpen: false,
  }),
  getters: {
    activeTeam(state): TeamInfo | TeamDetail | undefined {
      return state.teams.find((t) => t.id === state.activeTeamId)
        ?? state.details[String(state.activeTeamId)]
    },
    teamById(state) {
      return (id: string | number) =>
        state.teams.find((t) => String(t.id) === String(id)) ?? state.details[String(id)]
    },
    /* 我在某团队的角色 (来自 /auth/me team_roles; 详情页补充平台管理员直通) */
    myRoleOf(state) {
      return (teamId: string | number) =>
        useRbacStore().myTeamRoles[String(teamId)] ?? state.details[String(teamId)]?.myRole ?? undefined
    },
    /* 我的通知 (后端 GET /notices 已按可见性过滤, 仅 pending) */
    myNotices(state): (userId: number | string) => TeamNotice[] {
      return () => state.notices
    },
    isApproverOf() {
      return (teamId: string | number) => this.myRoleOf(teamId) === 'team_admin'
    },
  },
  actions: {
    /* 团队内权限判定 (按团队成员角色; 平台管理员直通) */
    can(teamId: string | number, perm: string): boolean {
      const rbac = useRbacStore()
      if (rbac.isPlatformAdmin) return true
      const roleId = this.myRoleOf(teamId)
      if (!roleId) return false
      return teamRoleHasPerm(roleId, perm)
    },
    async fetchTeams() {
      this.teams = await get<TeamInfo[]>('/teams')
    },
    setActiveTeam(id: number | null) {
      this.activeTeamId = id
      if (id == null) localStorage.removeItem('loginsight_active_team')
      else localStorage.setItem('loginsight_active_team', String(id))
    },
    openTeamBrowser() {
      this.browserOpen = true
    },
    closeTeamBrowser() {
      this.browserOpen = false
    },
    async fetchTeam(id: string | number) {
      const detail = await get<TeamDetail>(`/teams/${id}`)
      this.details[String(id)] = detail
      return detail
    },
    async fetchNotices() {
      this.notices = await get<TeamNotice[]>('/notices')
    },
    async createTeam(name: string, desc: string) {
      const team = await post<TeamInfo>('/teams', { name, desc })
      await this.fetchTeams()
      return team
    },
    async updateTeam(id: string | number, name: string, desc: string) {
      await put(`/teams/${id}`, { name, desc })
    },
    /* 智能诊断策略: 请求体保持后端 snake_case, 响应由 http 层驼峰化 */
    async updateDiagnosisPolicy(id: string | number, p: TeamDiagnosisPolicy) {
      await put(`/teams/${id}/diagnosis-policy`, {
        retention_enabled: p.retentionEnabled,
        retention_days: p.retentionDays,
        quota_enabled: p.quotaEnabled,
        max_sessions_per_user: p.maxSessionsPerUser,
        max_disk_mb_per_user: p.maxDiskMbPerUser,
      })
    },
    async deleteTeam(id: string | number) {
      await del(`/teams/${id}`)
      delete this.details[String(id)]
      this.appliedTeamIds = this.appliedTeamIds.filter((x) => x !== Number(id))
      await this.fetchTeams()
      if (String(this.activeTeamId) === String(id)) {
        const next = useRbacStore().isPlatformAdmin
          ? this.teams[0]
          : this.teams.find((t) => !!this.myRoleOf(t.id))
        this.setActiveTeam(next?.id ?? null)
      }
    },
    /* 主动退出团队; 无其他团队时后端自动加入 Free, 这里同步刷新我的团队角色 */
    async leaveTeam(id: string | number) {
      await post(`/teams/${id}/leave`)
      delete this.details[String(id)]
      await Promise.all([this.fetchTeams(), useRbacStore().fetchMe()])
      if (String(this.activeTeamId) === String(id)) {
        const next = this.teams.find((t) => t.isSystem) ?? this.teams[0]
        this.setActiveTeam(next?.id ?? null)
      }
    },
    async invite(teamId: string | number, toUserId: number, roleId: string) {
      await post(`/teams/${teamId}/invite`, { user_id: toUserId, role: roleId })
    },
    async apply(teamId: string | number) {
      await post(`/teams/${teamId}/apply`)
      const tid = Number(teamId)
      if (!this.appliedTeamIds.includes(tid)) this.appliedTeamIds.push(tid)
    },
    async setMemberRole(teamId: string | number, userId: number, roleId: string) {
      await put(`/teams/${teamId}/members/${userId}`, { role: roleId })
    },
    async removeMember(teamId: string | number, userId: number) {
      await del(`/teams/${teamId}/members/${userId}`)
    },
    async resolveNotice(noticeId: number, accept: boolean) {
      await post(`/notices/${noticeId}/resolve`, { accept })
    },
  },
})
