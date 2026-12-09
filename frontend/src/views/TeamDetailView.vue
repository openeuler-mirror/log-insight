<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useTeamsStore, DEFAULT_DIAGNOSIS_POLICY, type TeamDetail, type TeamDiagnosisPolicy } from '@/stores/teams'
import { useRbacStore } from '@/stores/rbac'
import { fmtTime } from '@/parser/types'
import { TEAM_ROLES, teamRoleById } from '@/rbac/permissions'
import { apiError } from '@/api/http'
import Icon from '@/components/Icon.vue'
import TeamRolesPanel from '@/components/TeamRolesPanel.vue'
import TeamAuditPanel from '@/components/TeamAuditPanel.vue'
import TeamLlmPanel from '@/components/team/TeamLlmPanel.vue'
import TeamUsagePanel from '@/components/team/TeamUsagePanel.vue'
import RulesView from '@/views/RulesView.vue'

const route = useRoute()
const rr = useRouter()
const teamsStore = useTeamsStore()
const rbac = useRbacStore()

/* 团队管理直接展示顶栏当前团队的详情; /teams/:id 仍支持按 id 打开 */
const routeTeamId = computed(() => String(route.params.id ?? ''))
const teamId = computed(() => routeTeamId.value || String(teamsStore.activeTeamId ?? ''))
const team = computed<TeamDetail | undefined>(() => teamsStore.details[teamId.value])
const loadErr = ref('')
/* 仅已加入团队 (或平台管理员) 才能进入 */
const canEnterTeam = computed(() =>
  !!teamId.value && (rbac.isPlatformAdmin || !!teamsStore.myRoleOf(teamId.value)),
)

async function loadTeam() {
  if (!teamId.value) return
  loadErr.value = ''
  try {
    await teamsStore.fetchTeam(teamId.value)
  } catch (e) {
    loadErr.value = apiError(e)
  }
}
onMounted(() => {
  if (!teamId.value) return
  if (canEnterTeam.value) teamsStore.setActiveTeam(Number(teamId.value))
  loadTeam()
})
watch(teamId, () => {
  if (!teamId.value) {
    loadErr.value = ''
    return
  }
  if (canEnterTeam.value) teamsStore.setActiveTeam(Number(teamId.value))
  loadTeam()
})

/* 未加入团队的申请入口 */
const gateErr = ref('')
const gateApplied = computed(() => !!team.value && teamsStore.appliedTeamIds.includes(team.value.id))
async function applyFromGate() {
  if (!team.value) return
  gateErr.value = ''
  try {
    await teamsStore.apply(team.value.id)
  } catch (e) {
    gateErr.value = apiError(e)
  }
}

/* 团队内权限（按团队成员角色） */
function can(perm: string): boolean {
  return team.value ? teamsStore.can(team.value.id, perm) : false
}
const myRole = computed(() => (team.value ? teamsStore.myRoleOf(team.value.id) : undefined))
const isApprover = computed(() => !!team.value && teamsStore.isApproverOf(team.value.id))
/* 系统默认团队 (Free): 信息/大模型/规则集仅其创建者 admin 可改, 其他成员只读 */
const sysConfigLocked = computed(() =>
  !!team.value?.isSystem && team.value.ownerUserId !== rbac.currentUserId,
)
/* 大模型页签: 有 llm:manage 可看; 系统团队 (Free) 成员也可查看 (只读) */
const canViewLlm = computed(() => {
  if (!team.value) return false
  return can('llm:manage') || (team.value.isSystem && can('llm:use'))
})

const TAB_KEYS = ['members', 'rules', 'llm', 'chat', 'usage', 'audit'] as const
type TabKey = (typeof TAB_KEYS)[number]
const tab = ref<TabKey>((TAB_KEYS as readonly string[]).includes(route.query.tab as string) ? (route.query.tab as TabKey) : 'members')

/* 页签权限：团队加载后将无权限的外部带参页签回落到成员 */
const TAB_PERM: Partial<Record<TabKey, string>> = {
  rules: 'rule:view',
  llm: 'llm:manage',
  chat: 'team:role',
  usage: 'llm:usage',
  audit: 'audit:view',
}
watch([tab, team], () => {
  if (!team.value) return
  if (tab.value === 'llm' && !canViewLlm.value) {
    tab.value = 'members'
    return
  }
  const perm = TAB_PERM[tab.value]
  if (perm && !can(perm)) tab.value = 'members'
})
/* 支持从其他页面通过 ?tab= 深链直接打开指定页签 */
watch(() => route.query.tab as string, (v) => {
  if ((TAB_KEYS as readonly string[]).includes(v)) tab.value = v as TabKey
})

/* ---------- 团队设置 ---------- */
const showEdit = ref(false)
const editForm = ref({ name: '', desc: '' })
const saveErr = ref('')
function openEdit() {
  if (!team.value) return
  editForm.value = { name: team.value.name, desc: team.value.desc }
  saveErr.value = ''
  showEdit.value = true
}
async function saveTeam() {
  if (!team.value || !editForm.value.name) return
  saveErr.value = ''
  try {
    await teamsStore.updateTeam(team.value.id, editForm.value.name, editForm.value.desc)
    await loadTeam()
    showEdit.value = false
  } catch (e) {
    saveErr.value = apiError(e)
  }
}

/* ---------- 对话页签: 诊断会话策略 ---------- */
const policyErr = ref('')
const policyMsg = ref('')
const policyForm = ref<TeamDiagnosisPolicy>({ ...DEFAULT_DIAGNOSIS_POLICY })
/* 保存提示 3 秒后自动消失; 重复保存在计时未结束时重新开始计时 */
let policyMsgTimer: ReturnType<typeof setTimeout> | null = null
function clearPolicyMsg() {
  if (policyMsgTimer) {
    clearTimeout(policyMsgTimer)
    policyMsgTimer = null
  }
  policyMsg.value = ''
}
function flashPolicySaved() {
  clearPolicyMsg()
  policyMsg.value = '已保存'
  policyMsgTimer = setTimeout(clearPolicyMsg, 2000)
}
onUnmounted(clearPolicyMsg)
/* 进入页签时回填已保存策略 */
watch([tab, team], () => {
  if (tab.value !== 'chat' || !team.value) return
  policyForm.value = { ...DEFAULT_DIAGNOSIS_POLICY, ...(team.value.diagnosisPolicy ?? {}) }
  policyErr.value = ''
  clearPolicyMsg()
})
async function savePolicy() {
  if (!team.value) return
  policyErr.value = ''
  clearPolicyMsg()
  try {
    await teamsStore.updateDiagnosisPolicy(team.value.id, policyForm.value)
    await loadTeam()
    flashPolicySaved()
  } catch (e) {
    policyErr.value = apiError(e)
  }
}

/* ---------- 删除团队 ---------- */
const showDelete = ref(false)
const deleteName = ref('')
const deleteErr = ref('')
const deleting = ref(false)
function openDelete() {
  deleteName.value = ''
  deleteErr.value = ''
  showDelete.value = true
}
async function confirmDelete() {
  if (!team.value || deleteName.value.trim() !== team.value.name) return
  deleting.value = true
  deleteErr.value = ''
  try {
    await teamsStore.deleteTeam(team.value.id)
    showDelete.value = false
    if (!teamsStore.activeTeamId) rr.push('/dashboard')
    else if (route.params.id) rr.push('/teams')
  } catch (e) {
    deleteErr.value = apiError(e)
  } finally {
    deleting.value = false
  }
}

/* ---------- 主动退出团队 ---------- */
const leaveErr = ref('')
/* 非系统团队、非创建人的成员可退出; 退出后无团队时后端自动加入 Free */
const canLeave = computed(() =>
  !!team.value && !team.value.isSystem
  && team.value.ownerUserId !== rbac.currentUserId
  && team.value.members.some((m) => m.userId === rbac.currentUserId),
)
async function leaveTeam() {
  if (!team.value) return
  if (!window.confirm(`确认退出团队「${team.value.name}」？\n退出后若已无其他团队，将自动加入 Free 团队。`)) return
  leaveErr.value = ''
  try {
    await teamsStore.leaveTeam(team.value.id)
    rr.push('/teams')
  } catch (e) {
    leaveErr.value = apiError(e)
  }
}

/* ---------- 成员与审批 ---------- */
const memberErr = ref('')
const pendingApplies = computed(() => team.value?.pendingApplies ?? [])
async function resolveApply(id: number, accept: boolean) {
  memberErr.value = ''
  try {
    await teamsStore.resolveNotice(id, accept)
    await Promise.all([loadTeam(), teamsStore.fetchNotices()])
  } catch (e) {
    memberErr.value = apiError(e)
  }
}

const showRoles = ref(false)
const showInvite = ref(false)
const inviteForm = ref({ userId: '' as number | '', roleId: 'member' })
const inviteErr = ref('')
const inviteCandidates = computed(() =>
  rbac.users.filter((m) => !team.value?.members.some((x) => x.userId === m.id)),
)
watch(showInvite, (v) => {
  if (v) {
    inviteErr.value = ''
    rbac.ensureUsers().catch(() => {})
  }
})
async function invite() {
  if (!inviteForm.value.userId || !team.value) return
  inviteErr.value = ''
  try {
    await teamsStore.invite(team.value.id, inviteForm.value.userId, inviteForm.value.roleId)
    inviteForm.value = { userId: '', roleId: 'member' }
    showInvite.value = false
  } catch (e) {
    inviteErr.value = apiError(e)
  }
}
async function changeRole(userId: number, roleId: string) {
  if (!team.value) return
  memberErr.value = ''
  try {
    await teamsStore.setMemberRole(team.value.id, userId, roleId)
    await loadTeam()
  } catch (e) {
    memberErr.value = apiError(e)
  }
}
async function revoke(userId: number, name: string) {
  if (!team.value) return
  if (!window.confirm(`确认将 ${name} 移出团队？`)) return
  memberErr.value = ''
  try {
    await teamsStore.removeMember(team.value.id, userId)
    await loadTeam()
  } catch (e) {
    memberErr.value = apiError(e)
  }
}
</script>

<template>
  <div v-if="!teamId" class="o-empty o-card">
    <div class="icon"><Icon name="users" :size="28" /></div>
    <div>尚未进入团队</div>
    <button class="o-btn o-btn--primary" @click="teamsStore.openTeamBrowser()">浏览团队</button>
  </div>
  <div v-else-if="loadErr" class="o-empty o-card">
    <div class="icon"><Icon name="alert" :size="28" /></div>
    <div>{{ loadErr }}</div>
  </div>
  <template v-else-if="team">
    <div v-if="!canEnterTeam" class="o-card join-gate">
      <div class="o-card__title">尚未加入「{{ team.name }}」</div>
      <div class="o-text-3" style="font-size: 13px; line-height: 1.7">{{ team.desc || '该团队暂未填写描述' }}</div>
      <div v-if="gateErr" class="o-badge o-badge--danger" style="margin-top: 10px">{{ gateErr }}</div>
      <div class="o-row" style="gap: 8px; margin-top: 14px">
        <template v-if="team.isSystem">
          <span class="o-badge o-badge--outline">系统默认团队 · 登录后自动加入</span>
        </template>
        <template v-else>
          <button v-if="!gateApplied" class="o-btn o-btn--primary" @click="applyFromGate">+ 申请加入</button>
          <span v-else class="o-badge o-badge--outline">申请中...</span>
        </template>
        <button class="o-btn" @click="teamsStore.openTeamBrowser()">浏览其他团队</button>
      </div>
    </div>

    <template v-else>
    <div class="team-head-bar">
      <div class="info">
        <h2>
          {{ team.name }}
          <span v-if="team.isSystem" class="o-badge o-badge--outline">系统默认</span>
          <span v-if="myRole" class="o-badge o-badge--brand">我 · {{ teamRoleById(myRole)?.name }}</span>
          <span class="o-badge o-badge--outline">{{ team.memberCount }} 成员</span>
        </h2>
        <div class="sub">{{ team.desc }} · 建于 {{ (team.createdAt || '').slice(0, 10) }}</div>
      </div>
      <div class="o-row" style="gap: 8px">
        <button v-if="can('team:role') && !sysConfigLocked" class="o-btn" @click="openEdit">团队设置</button>
        <button v-if="canLeave" class="o-btn" @click="leaveTeam">退出团队</button>
        <button v-if="can('team:delete') && !team.isSystem" class="o-btn o-btn--danger" @click="openDelete">删除团队</button>
      </div>
    </div>

    <div v-if="leaveErr" class="o-badge o-badge--danger" style="margin-bottom: 12px">{{ leaveErr }}</div>

    <div v-if="team.isSystem" class="sys-tip">
      <Icon name="alert" :size="14" />
      <span>系统默认团队：新用户注册后自动加入；团队信息、大模型与规则集由 admin 统一配置，其他成员不可修改。</span>
    </div>

    <nav class="o-page-nav">
      <button class="o-page-nav__item" :class="{ active: tab === 'members' }" @click="tab = 'members'">
        成员 <span class="count">{{ team.memberCount }}</span>
      </button>
      <button v-if="can('rule:view')" class="o-page-nav__item" :class="{ active: tab === 'rules' }" @click="tab = 'rules'">
        规则集
      </button>
      <button v-if="canViewLlm" class="o-page-nav__item" :class="{ active: tab === 'llm' }" @click="tab = 'llm'">
        大模型
      </button>
      <button v-if="can('team:role') && !sysConfigLocked" class="o-page-nav__item" :class="{ active: tab === 'chat' }" @click="tab = 'chat'">
        对话
      </button>
      <button v-if="can('llm:usage')" class="o-page-nav__item" :class="{ active: tab === 'usage' }" @click="tab = 'usage'">
        用量
      </button>
      <button v-if="can('audit:view')" class="o-page-nav__item" :class="{ active: tab === 'audit' }" @click="tab = 'audit'">
        审计
      </button>
    </nav>

    <!-- ====== 成员 Tab ====== -->
    <section v-if="tab === 'members'">
      <!-- 待审批申请 -->
      <div v-if="pendingApplies.length && isApprover" class="o-card apply-card">
        <div class="o-card__title">
          待审批申请
          <span class="hint">{{ pendingApplies.length }} 条 · 也可在右上角通知中心处理</span>
        </div>
        <div v-if="memberErr" class="o-badge o-badge--danger" style="margin-bottom: 8px">{{ memberErr }}</div>
        <div v-for="n in pendingApplies" :key="n.id" class="apply-row">
          <div class="apply-info">
            <b>{{ n.fromUserName }}</b>
            <span class="o-mono o-text-3">{{ n.role === 'team_admin' ? '申请为管理员' : '申请加入' }} · {{ fmtTime(n.createdAt) }}</span>
          </div>
          <div class="o-row" style="gap: 8px">
            <button class="o-btn o-btn--sm o-btn--primary" @click="resolveApply(n.id, true)">同意</button>
            <button class="o-btn o-btn--sm" @click="resolveApply(n.id, false)">拒绝</button>
          </div>
        </div>
      </div>

      <div class="o-operate-bar">
        <div class="o-operate-left">
          <span class="o-text-3" style="font-size: 13px">团队内固定两角色：管理员 / 普通用户</span>
          <button class="o-btn o-btn--sm o-btn--text" @click="showRoles = true">权限说明</button>
        </div>
        <div class="o-operate-right">
          <button v-if="can('team:invite') && !sysConfigLocked" class="o-btn o-btn--primary" @click="showInvite = true">+ 邀请成员</button>
        </div>
      </div>

      <div class="o-table-wrap">
        <table class="o-table o-table--sticky-action">
          <thead>
            <tr><th>成员</th><th>部门</th><th>邮箱</th><th>团队角色</th><th>操作</th></tr>
          </thead>
          <tbody>
            <tr v-if="!team.members.length">
              <td colspan="5"><div class="o-empty">团队暂无成员</div></td>
            </tr>
            <tr v-for="m in team.members" :key="m.userId">
              <td>
                <div class="o-row" style="gap: 8px">
                  <span class="avatar" :style="{ background: `hsl(${m.avatarHue ?? 210}, 60%, 48%)` }">
                    {{ m.name.slice(0, 1) }}
                  </span>
                  <b>{{ m.name }}</b>
                </div>
              </td>
              <td class="o-text-3">{{ m.dept || '—' }}</td>
              <td class="o-mono o-text-3">{{ m.email || '—' }}</td>
              <td>
                <select
                  v-if="can('team:role') && !sysConfigLocked && m.userId !== team.ownerUserId"
                  class="o-select role-select"
                  :value="m.role"
                  @change="changeRole(m.userId, ($event.target as HTMLSelectElement).value)"
                >
                  <option v-for="r in TEAM_ROLES" :key="r.id" :value="r.id">{{ r.name }}</option>
                </select>
                <span v-else class="o-badge" :class="m.role === 'team_admin' ? 'o-badge--primary' : 'o-badge--outline'">
                  {{ teamRoleById(m.role)?.name ?? m.role }}
                </span>
              </td>
              <td>
                <button
                  v-if="can('team:remove') && !sysConfigLocked && m.userId !== team.ownerUserId"
                  class="o-btn o-btn--sm o-btn--text o-btn--danger"
                  @click="revoke(m.userId, m.name)"
                >
                  移出团队
                </button>
                <span v-else class="o-mono o-text-3">—</span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- ====== 规则集 Tab ====== -->
    <section v-else-if="tab === 'rules'">
      <RulesView :team-id="team.id" embedded :readonly="sysConfigLocked" />
    </section>

    <!-- ====== 大模型 Tab ====== -->
    <section v-else-if="tab === 'llm'">
      <TeamLlmPanel :team-id="team.id" :readonly="sysConfigLocked" />
    </section>

    <!-- ====== 对话 Tab: 智能诊断会话治理 ====== -->
    <section v-else-if="tab === 'chat'">
      <div class="o-card policy-card">
        <div class="o-card__title">
          诊断会话策略
          <span class="hint">保留期与配额，默认关闭</span>
        </div>
        <div class="o-form-item">
          <label class="o-form-item__label">会话保留期</label>
          <div class="policy-row">
            <label class="policy-toggle">
              <input v-model="policyForm.retentionEnabled" type="checkbox" />
              <span>启用</span>
            </label>
            <span class="o-text-3">超过</span>
            <input
              v-model.number="policyForm.retentionDays"
              class="o-input policy-num"
              type="number"
              min="1"
              max="3650"
              :disabled="!policyForm.retentionEnabled"
            />
            <span class="o-text-3">天未更新的会话自动清理（含工作区文件）</span>
          </div>
        </div>
        <div class="o-form-item">
          <label class="o-form-item__label">配额</label>
          <div class="policy-row">
            <label class="policy-toggle">
              <input v-model="policyForm.quotaEnabled" type="checkbox" />
              <span>启用</span>
            </label>
            <span class="o-text-3">每人最多</span>
            <input
              v-model.number="policyForm.maxSessionsPerUser"
              class="o-input policy-num"
              type="number"
              min="1"
              max="1000"
              :disabled="!policyForm.quotaEnabled"
            />
            <span class="o-text-3">个会话，磁盘</span>
            <input
              v-model.number="policyForm.maxDiskMbPerUser"
              class="o-input policy-num"
              type="number"
              min="1"
              max="1048576"
              :disabled="!policyForm.quotaEnabled"
            />
            <span class="o-text-3">MB</span>
          </div>
          <div class="o-text-3 policy-hint">
            两个开关默认关闭；开启后新建会话与导入本机文件时校验配额，保留期由后台每小时清理一次。
          </div>
        </div>
        <div class="o-row" style="gap: 12px; align-items: center">
          <button class="o-btn o-btn--primary" @click="savePolicy">保存</button>
          <span v-if="policyMsg" class="o-badge o-badge--brand">{{ policyMsg }}</span>
          <span v-if="policyErr" class="o-badge o-badge--danger">{{ policyErr }}</span>
        </div>
      </div>
    </section>

    <!-- ====== 用量 Tab ====== -->
    <section v-else-if="tab === 'usage'">
      <TeamUsagePanel :team-id="team.id" :can-view-all="can('llm:usage')" />
    </section>

    <!-- ====== 审计 Tab ====== -->
    <section v-else-if="tab === 'audit'">
      <TeamAuditPanel :team-id="String(team.id)" />
    </section>

    <!-- 团队设置弹窗 -->
    <div v-if="showEdit" class="o-modal-mask" @click.self="showEdit = false">
      <div class="o-modal">
        <div class="o-modal__title">团队设置 — {{ team.name }}</div>
        <div class="o-form-item">
          <label class="o-form-item__label required">团队名称</label>
          <input v-model="editForm.name" class="o-input" />
        </div>
        <div class="o-form-item">
          <label class="o-form-item__label">描述</label>
          <input v-model="editForm.desc" class="o-input" />
        </div>

        <div v-if="saveErr" class="o-badge o-badge--danger">{{ saveErr }}</div>
        <div class="o-modal__foot">
          <button class="o-btn" @click="showEdit = false">取消</button>
          <button class="o-btn o-btn--primary" @click="saveTeam">保存</button>
        </div>
      </div>
    </div>

    <!-- 删除团队弹窗（输入团队名称二次确认） -->
    <div v-if="showDelete" class="o-modal-mask" @click.self="showDelete = false">
      <div class="o-modal">
        <div class="o-modal__title">删除团队 — {{ team.name }}</div>
        <div class="o-text-3" style="font-size: 13px; line-height: 1.75">
          删除后不可恢复：团队成员、团队规则、知识库、大模型配置、解析任务及上传文件将一并清除；
          智能诊断历史会话与用量记录会保留，但不再归属该团队。
        </div>
        <div class="o-form-item" style="margin-top: 14px">
          <label class="o-form-item__label required">输入团队名称确认</label>
          <input v-model="deleteName" class="o-input" :placeholder="team.name" />
        </div>
        <div v-if="deleteErr" class="o-badge o-badge--danger">{{ deleteErr }}</div>
        <div class="o-modal__foot">
          <button class="o-btn" @click="showDelete = false">取消</button>
          <button
            class="o-btn o-btn--danger"
            :disabled="deleting || deleteName.trim() !== team.name"
            @click="confirmDelete"
          >
            {{ deleting ? '删除中…' : '确认删除' }}
          </button>
        </div>
      </div>
    </div>

    <!-- 角色权限说明弹窗（成员管理中按需查看） -->
    <div v-if="showRoles" class="o-modal-mask" @click.self="showRoles = false">
      <div class="o-modal role-modal">
        <div class="o-modal__title">团队角色与权限</div>
        <TeamRolesPanel />
        <div class="o-modal__foot">
          <button class="o-btn o-btn--primary" @click="showRoles = false">关闭</button>
        </div>
      </div>
    </div>

    <!-- 邀请成员弹窗（发出邀请通知，对方在右上角确认） -->
    <div v-if="showInvite" class="o-modal-mask" @click.self="showInvite = false">
      <div class="o-modal">
        <div class="o-modal__title">邀请成员加入 {{ team.name }}</div>
        <div class="o-form-item">
          <label class="o-form-item__label required">选择用户</label>
          <select v-model="inviteForm.userId" class="o-select">
            <option :value="''" disabled>请选择</option>
            <option v-for="m in inviteCandidates" :key="m.id" :value="m.id">{{ m.name }}（{{ m.dept }} · {{ m.email }}）</option>
          </select>
        </div>
        <div class="o-form-item">
          <label class="o-form-item__label required">团队角色</label>
          <select v-model="inviteForm.roleId" class="o-select">
            <option v-for="r in TEAM_ROLES" :key="r.id" :value="r.id">{{ r.name }} — {{ r.desc }}</option>
          </select>
        </div>
        <div v-if="inviteErr" class="o-badge o-badge--danger">{{ inviteErr }}</div>
        <div class="o-mono o-text-3" style="font-size: 12px">对方将在右上角通知中心收到邀请，确认后加入</div>
        <div class="o-modal__foot">
          <button class="o-btn" @click="showInvite = false">取消</button>
          <button class="o-btn o-btn--primary" @click="invite">发送邀请</button>
        </div>
      </div>
    </div>
    </template>
  </template>
  <div v-else class="o-empty o-card">团队加载中…</div>
</template>

<style scoped>
.team-head-bar {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 20px;
  flex-wrap: wrap;
}
.team-head-bar h2 {
  font-size: 20px;
  font-weight: 700;
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.team-head-bar .sub {
  font-size: 13px;
  color: var(--text-2);
  margin-top: 4px;
}
.sys-tip {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12.5px;
  color: var(--text-2);
  background: var(--primary-tint);
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  padding: 8px 12px;
  margin-bottom: 16px;
}
.apply-card {
  margin-bottom: 16px;
  border-left: 3px solid var(--warning);
}
.apply-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 0;
  border-bottom: 1px solid var(--border);
}
.apply-row:last-child {
  border-bottom: 0;
}
.apply-info {
  display: flex;
  align-items: center;
  gap: 12px;
  font-size: 13px;
  flex-wrap: wrap;
}
.avatar {
  width: 26px;
  height: 26px;
  border-radius: 50%;
  color: #fff;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 12px;
  flex: none;
}
.role-select {
  width: 130px;
  height: 30px;
  font-size: 13px;
}
.role-modal {
  width: 860px;
}
.policy-card {
  max-width: 720px;
}
.policy-row {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  font-size: 13px;
}
.policy-toggle {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  margin-right: 4px;
}
.policy-num {
  width: 92px;
  height: 30px;
  font-size: 13px;
}
.policy-hint {
  margin-top: 6px;
  font-size: 12px;
  line-height: 1.6;
}
</style>
