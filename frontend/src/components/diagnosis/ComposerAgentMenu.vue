<script setup lang="ts">
/* 输入框内的智能体选择: 已部署在后台的 agent 列表 + 平台管理员新增 */
import { computed, ref } from 'vue'
import { createAgent } from '@/api/diagnosis'
import type { AgentStatus } from '@/api/diagnosis'
import { apiError } from '@/api/http'
import { useRbacStore } from '@/stores/rbac'
import Icon from '@/components/Icon.vue'

const props = defineProps<{
  status: AgentStatus | null
  disabled?: boolean
}>()
const emit = defineEmits<{
  change: [agentId: string]
  created: []
}>()

const rbac = useRbacStore()
const open = ref(false)
const creating = ref(false)
const name = ref('')
const description = ref('')
const saving = ref(false)
const error = ref('')

const agents = computed(() => props.status?.agents || [])
const current = computed(
  () => agents.value.find((a) => a.id === props.status?.agentId) || agents.value[0],
)
const label = computed(() => current.value?.name || '智能体')
const canCreate = computed(() => rbac.isPlatformAdmin)

function toggle() {
  if (props.disabled) return
  open.value = !open.value
  if (open.value) {
    creating.value = false
    name.value = ''
    description.value = ''
    error.value = ''
  }
}

function close() {
  open.value = false
  creating.value = false
}

function pick(id: string) {
  if (id !== props.status?.agentId) emit('change', id)
  close()
}

async function submit() {
  if (!name.value.trim() || saving.value) return
  saving.value = true
  error.value = ''
  try {
    const created = await createAgent({
      name: name.value.trim(),
      description: description.value.trim(),
    })
    emit('created')
    emit('change', created.id)
    close()
  } catch (e) {
    error.value = apiError(e)
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <div class="menu-wrap" :class="{ disabled }">
    <button
      class="trigger"
      type="button"
      title="选择已部署的智能体"
      :disabled="disabled || !agents.length"
      @click="toggle"
    >
      <span class="agent">{{ label }}</span>
      <span v-if="current?.builtin" class="tag tag--trigger">默认</span>
      <span class="chev" :class="{ open }"><Icon name="caret-down" :size="12" /></span>
    </button>

    <div v-if="open" class="backdrop" @click="close"></div>
    <div v-if="open" class="menu">
      <template v-if="!creating">
        <div class="group-head">已部署智能体</div>
        <button
          v-for="agent in agents"
          :key="agent.id"
          type="button"
          class="row"
          :class="{ on: agent.id === current?.id, off: !agent.available }"
          :disabled="!agent.available"
          :title="agent.description || agent.name"
          @click="pick(agent.id)"
        >
          <span class="row-main">
            <span class="name">
              {{ agent.name }}
              <span v-if="agent.builtin" class="tag">默认</span>
              <span v-else-if="!agent.available" class="tag tag--off">运行时未安装</span>
            </span>
            <span v-if="agent.description" class="desc">{{ agent.description }}</span>
          </span>
          <span v-if="agent.id === current?.id" class="tick"><Icon name="check" :size="13" /></span>
        </button>
        <button
          v-if="canCreate"
          type="button"
          class="row add-row"
          @click="creating = true"
        >
          <span class="row-main"><span class="name">+ 新增智能体</span></span>
        </button>
      </template>

      <template v-else>
        <div class="pane-head">
          <button class="back" type="button" @click="creating = false">
            <Icon name="chevron-left" :size="12" />新增智能体
          </button>
        </div>
        <div class="form">
          <label class="field">
            <span>名称</span>
            <input v-model="name" class="input" maxlength="64" placeholder="例如：Linux 内核排障" />
          </label>
          <label class="field">
            <span>说明</span>
            <input v-model="description" class="input" maxlength="300" placeholder="可选，便于成员识别" />
          </label>
          <p class="hint">保存后会在后台 agents 目录生成骨架（AGENTS.md + skills），可继续编辑后立即生效。</p>
          <p v-if="error" class="err">{{ error }}</p>
          <div class="actions">
            <button type="button" class="btn" :disabled="saving" @click="creating = false">取消</button>
            <button type="button" class="btn btn--primary" :disabled="saving || !name.trim()" @click="submit">
              {{ saving ? '创建中…' : '创建' }}
            </button>
          </div>
        </div>
      </template>
    </div>
  </div>
</template>

<style scoped>
.menu-wrap {
  position: relative;
  flex: none;
}
.trigger {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  max-width: 220px;
  height: 30px;
  padding: 0 10px;
  border: 1px solid var(--border);
  border-radius: var(--radius);
  background: var(--surface);
  color: var(--text-2);
  font: inherit;
  font-size: 12px;
  cursor: pointer;
}
.trigger:hover:not(:disabled) {
  border-color: var(--primary);
  color: var(--primary);
}
.trigger:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}
.agent {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.chev {
  opacity: 0.6;
  display: inline-flex;
  align-items: center;
  transition: transform 0.15s;
}
/* 触发按钮内的「默认」标记: 比列表里的标签更紧凑 */
.tag--trigger {
  flex: none;
  padding: 0 4px;
  font-size: 9.5px;
  line-height: 14px;
}
.chev.open {
  transform: rotate(180deg);
}
.backdrop {
  position: fixed;
  inset: 0;
  z-index: 40;
}
.menu {
  position: absolute;
  left: 0;
  bottom: calc(100% + 8px);
  z-index: 41;
  width: 320px;
  max-width: calc(100vw - 40px);
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-2);
  padding: 6px;
  display: flex;
  flex-direction: column;
  max-height: 60vh;
  overflow: auto;
}
.group-head {
  padding: 8px 10px 4px;
  font-size: 10.5px;
  letter-spacing: 0.02em;
  color: var(--text-4);
}
.row {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  padding: 8px 10px;
  border: none;
  border-radius: var(--radius);
  background: transparent;
  color: var(--text-1);
  font: inherit;
  font-size: 12.5px;
  text-align: left;
  cursor: pointer;
}
.row:hover,
.row.on {
  background: var(--bg);
}
.row.off {
  cursor: not-allowed;
  opacity: 0.55;
}
.row-main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.name {
  display: flex;
  align-items: center;
  gap: 6px;
  font-weight: 400;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.tag {
  flex: none;
  padding: 0 5px;
  border-radius: 999px;
  background: var(--primary-soft);
  color: var(--primary);
  font-size: 10px;
  line-height: 16px;
}
.tag--off {
  background: var(--surface-3);
  color: var(--text-4);
}
.desc {
  font-size: 11px;
  color: var(--text-4);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.tick {
  flex: none;
  color: var(--primary);
  display: inline-flex;
  align-items: center;
}
.add-row .name {
  color: var(--primary);
}
.pane-head {
  display: flex;
  align-items: center;
  padding: 6px 6px 8px;
  border-bottom: 1px solid var(--border);
  margin-bottom: 6px;
}
.back {
  border: none;
  background: transparent;
  color: var(--primary);
  font: inherit;
  font-size: 12px;
  cursor: pointer;
  padding: 2px 4px;
  display: inline-flex;
  align-items: center;
  gap: 2px;
}
.form {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 2px 6px 6px;
}
.field {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 11.5px;
  color: var(--text-3);
}
.input {
  height: 30px;
  padding: 0 8px;
  border: 1px solid var(--border);
  border-radius: var(--radius);
  background: var(--surface);
  color: var(--text-1);
  font: inherit;
  font-size: 12px;
  outline: none;
}
.input:focus {
  border-color: var(--primary);
}
.hint {
  margin: 0;
  font-size: 11px;
  line-height: 1.5;
  color: var(--text-4);
}
.err {
  margin: 0;
  font-size: 11.5px;
  color: var(--danger);
}
.actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
.btn {
  height: 28px;
  padding: 0 12px;
  border: 1px solid var(--border);
  border-radius: var(--radius);
  background: var(--surface);
  color: var(--text-2);
  font: inherit;
  font-size: 12px;
  cursor: pointer;
}
.btn--primary {
  border-color: var(--primary);
  background: var(--primary);
  color: #fff;
}
.btn:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}
</style>
