<script setup lang="ts">
import { reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useRbacStore } from '@/stores/rbac'
import { apiError } from '@/api/http'
import ErrorAlert from '@/components/ErrorAlert.vue'

const rr = useRouter()
const rbac = useRbacStore()

const form = reactive({ username: '', displayName: '', email: '', password: '', confirm: '' })
const showPwd = ref(false)
const loading = ref(false)
const err = ref('')

const USERNAME_RE = /^[A-Za-z0-9_.-]{3,64}$/
const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

function validate(): string {
  const username = form.username.trim()
  if (!username) return '请输入用户名'
  if (!USERNAME_RE.test(username)) return '用户名需 3-64 位，仅支持字母、数字、下划线、点、短横线'
  if (form.displayName.trim().length > 64) return '显示名不能超过 64 个字符'
  if (form.email.trim() && !EMAIL_RE.test(form.email.trim())) return '邮箱格式不正确'
  if (form.password.length < 6) return '密码至少 6 位'
  if (form.password.length > 64) return '密码不能超过 64 位'
  if (form.password !== form.confirm) return '两次输入的密码不一致'
  return ''
}

async function submit() {
  if (loading.value) return
  err.value = validate()
  if (err.value) return
  loading.value = true
  try {
    await rbac.register({
      username: form.username.trim(),
      password: form.password,
      displayName: form.displayName.trim(),
      email: form.email.trim(),
    })
    rr.push('/dashboard')
  } catch (e) {
    err.value = apiError(e)
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="register shell--paper">
    <div class="panel">
      <div class="brand">
        <span class="mark">L</span>
        <div>
          <h1>注册账号</h1>
          <p>创建后自动加入 Free 团队，可立即开始使用</p>
        </div>
      </div>

      <form class="form" @submit.prevent="submit">
        <div class="o-form-item">
          <label class="o-form-item__label required">用户名</label>
          <input
            v-model="form.username"
            class="o-input"
            placeholder="3-64 位字母、数字、下划线、点或短横线"
            autocomplete="username"
          />
        </div>
        <div class="o-form-item">
          <label class="o-form-item__label">显示名</label>
          <input v-model="form.displayName" class="o-input" placeholder="留空则使用用户名" />
        </div>
        <div class="o-form-item">
          <label class="o-form-item__label">邮箱</label>
          <input v-model="form.email" class="o-input" type="email" placeholder="可选，用于账号联系" autocomplete="email" />
        </div>
        <div class="o-form-item">
          <label class="o-form-item__label required">密码</label>
          <div class="pwd-row">
            <input
              v-model="form.password"
              class="o-input"
              :type="showPwd ? 'text' : 'password'"
              placeholder="至少 6 位"
              autocomplete="new-password"
            />
            <button type="button" class="o-btn o-btn--sm" @click="showPwd = !showPwd">
              {{ showPwd ? '隐藏' : '显示' }}
            </button>
          </div>
        </div>
        <div class="o-form-item">
          <label class="o-form-item__label required">确认密码</label>
          <input
            v-model="form.confirm"
            class="o-input"
            :type="showPwd ? 'text' : 'password'"
            placeholder="再次输入密码"
            autocomplete="new-password"
          />
        </div>
        <ErrorAlert v-if="err" :text="err" style="margin-bottom: 10px" @close="err = ''" />
        <button class="o-btn o-btn--primary o-btn--lg" type="submit" :disabled="loading">
          <span v-if="!loading">注 册</span>
          <span v-else class="o-row" style="gap: 8px"><span class="spin" />注册中…</span>
        </button>
      </form>

      <div class="note">
        Free 团队是系统默认团队：大模型与规则集由系统管理员统一配置，成员可直接使用。
      </div>

      <div class="alt">
        已有账号？<RouterLink to="/login">返回登录</RouterLink>
      </div>
    </div>
  </div>
</template>

<style scoped>
.register {
  min-height: 100vh;
  display: flex;
  align-items: center;
  justify-content: center;
  background: var(--surface-3);
  color: var(--text-1);
  padding: 24px;
}
.panel {
  width: 480px;
  max-width: 100%;
  max-height: calc(100vh - 48px);
  overflow: auto;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-xl);
  padding: 32px 36px;
}
.brand {
  display: flex;
  gap: 14px;
  align-items: center;
  margin-bottom: 22px;
}
.mark {
  width: 40px;
  height: 40px;
  border-radius: var(--radius);
  background: var(--primary);
  color: #fff;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 18px;
  font-weight: 600;
}
.brand h1 {
  font-size: 17px;
  font-weight: 600;
  letter-spacing: -0.01em;
  color: var(--text-1);
}
.brand p {
  font-size: 12.5px;
  color: var(--text-3);
  margin-top: 2px;
}
.form {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.pwd-row {
  display: flex;
  gap: 8px;
}
.pwd-row .o-input {
  flex: 1;
}
.o-btn--lg {
  height: 40px;
  font-size: 14px;
  justify-content: center;
  margin-top: 6px;
}
.note {
  margin-top: 16px;
  padding: 10px 12px;
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  background: var(--primary-tint);
  color: var(--text-2);
  font-size: 12.5px;
  line-height: 1.6;
}
.alt {
  margin-top: 14px;
  text-align: center;
  font-size: 12.5px;
  color: var(--text-2);
}
.alt a {
  color: var(--primary);
  text-decoration: none;
  font-weight: 500;
}
.alt a:hover {
  text-decoration: underline;
}
.spin {
  width: 12px;
  height: 12px;
  border: 2px solid rgba(255, 255, 255, 0.4);
  border-top-color: #fff;
  border-radius: 50%;
  animation: rot 0.8s linear infinite;
  display: inline-block;
}
@keyframes rot {
  to { transform: rotate(360deg); }
}
</style>
