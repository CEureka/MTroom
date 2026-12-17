<template>
  <div>
    <el-card>
      <template #header>
        <div style="font-size: 16px; font-weight: bold">
          <span>AI智能助手</span>
        </div>
      </template>

      <div
        ref="listRef"
        style="
          height: 480px;
          overflow-y: auto;
          padding: 8px 4px;
          background-color: #fafafa;
          border-radius: 6px;
        "
      >
        <div
          v-for="(item, index) in messages"
          :key="index"
          :style="{
            display: 'flex',
            justifyContent: item.role === 'user' ? 'flex-end' : 'flex-start',
            marginBottom: '12px'
          }"
        >
          <div
            :style="{
              maxWidth: '70%',
              padding: '10px 12px',
              borderRadius: '8px',
              backgroundColor: item.role === 'user' ? '#409eff' : '#fff',
              color: item.role === 'user' ? '#fff' : '#333',
              lineHeight: '1.6',
              boxShadow: '0 1px 2px rgba(0, 0, 0, 0.06)'
            }"
            v-html="parseMarkdown(item.content)"
          ></div>
        </div>
      </div>

      <div
        v-if="pendingReservation"
        style="
          margin-top: 12px;
          padding: 12px;
          background: #ecf5ff;
          border: 1px solid #d9ecff;
          border-radius: 6px;
        "
      >
        <div style="font-size: 13px; font-weight: bold; margin-bottom: 8px">待确认预约单</div>
        <div style="font-size: 13px; line-height: 1.8; color: #303133">
          <div>实验室：{{ pendingReservation.lab_name }}（ID: {{ pendingReservation.lab_id }}）</div>
          <div v-if="pendingReservation.equipment_name">
            设备：{{ pendingReservation.equipment_name }}（ID: {{ pendingReservation.equipment_id }}）
          </div>
          <div>日期：{{ pendingReservation.date }}</div>
          <div>时间：{{ pendingReservation.start_time }} - {{ pendingReservation.end_time }}</div>
        </div>
        <div style="margin-top: 10px; display: flex; gap: 8px">
          <el-button type="primary" size="small" :loading="submitting" @click="confirmReservation">
            确认预约
          </el-button>
          <el-button size="small" @click="pendingReservation = null">放弃</el-button>
        </div>
      </div>

      <div style="margin-top: 12px; display: flex; gap: 8px; align-items: flex-end">
        <el-input
          v-model="input"
          type="textarea"
          :rows="2"
          placeholder="问问实验室怎么预约、开放时间..."
          @keydown.enter.exact.prevent="handleSend"
          @keydown.enter.shift.stop
        ></el-input>
        <el-button type="primary" @click="handleSend" :loading="loading">发送</el-button>
      </div>
    </el-card>
  </div>
</template>

<script setup>
import { chatApi } from '@/api/ai'
import { createReservationApi } from '@/api/reservation'
import { ElMessage } from 'element-plus'
import { ref, nextTick } from 'vue'
import { marked } from 'marked'
import DOMPurify from 'dompurify' // 过滤危险的 HTML，防止 XSS 攻击

const messages = ref([
  {
    role: 'assistant',
    content:
      '你好，我是实验室预约助手。可以问规则和开放实验室，也可以说「帮我预约明天下午的实验室」，我会生成预约单，由你点按钮确认提交。'
  }
])
const input = ref('')
const loading = ref(false)
const submitting = ref(false)
const pendingReservation = ref(null)
const listRef = ref()

const scrollToBottom = () => {
  nextTick(() => {
    const elem = listRef.value
    if (elem) elem.scrollTop = elem.scrollHeight
  })
}

// 从 AI 回复里提取预约单标记，并把标记本身从展示文本里去掉
const parseReservation = (text) => {
  if (!text) return { content: '', reservation: null }
  const match = text.match(
    /\[\[RESERVATION\]\](.*?)\[\[\/RESERVATION\]\]/s
  )
  if (!match) return { content: text, reservation: null }
  try {
    const reservation = JSON.parse(match[1].trim())
    if (!reservation.lab_id || !reservation.date || !reservation.start_time || !reservation.end_time) {
      return { content: text, reservation: null }
    }
    return {
      content: text.replace(match[0], '').trim(),
      reservation
    }
  } catch (e) {
    console.error('预约单解析失败:', e)
    return { content: text, reservation: null }
  }
}

// 真正的落库动作：走列表页同一个预约接口
const confirmReservation = async () => {
  const item = pendingReservation.value
  if (!item || submitting.value) return
  // 兜底校验：模型偶尔仍会算错日期，不能让非法预约单直接提交
  const today = new Date()
  today.setHours(0, 0, 0, 0)
  const picked = new Date(item.date + 'T00:00:00')
  if (Number.isNaN(picked.getTime()) || picked < today) {
    ElMessage.error('预约日期无效或已过期，请重新告诉助手日期')
    pendingReservation.value = null
    return
  }
  if (item.start_time >= item.end_time) {
    ElMessage.error('预约时段无效，请重新生成预约单')
    return
  }
  submitting.value = true
  try {
    const res = await createReservationApi({
      lab_id: Number(item.lab_id),
      equipment_id: item.equipment_id ? Number(item.equipment_id) : null,
      date: item.date,
      start_time: item.start_time,
      end_time: item.end_time,
      remark: item.remark || null
    })
    if (res.code === 200) {
      ElMessage.success('预约已提交，请等待管理员审核')
      pendingReservation.value = null
      messages.value.push({
        role: 'assistant',
        content: '预约已提交，请等待管理员审核。你可以在「我的预约」里查看。'
      })
      scrollToBottom()
    }
  } finally {
    submitting.value = false
  }
}

const handleSend = async () => {
  const text = input.value.trim()
  if (!text || loading.value) return
  messages.value.push({ role: 'user', content: text })
  input.value = ''
  loading.value = true
  scrollToBottom()
  try {
    const history = messages.value.filter(
      (item) => item.role === 'user' || item.role === 'assistant'
    )
    const data = { messages: history }
    console.log(data)
    const res = await chatApi(data)
    if (res.code === 200) {
      const { content, reservation } = parseReservation(res.data?.content)
      messages.value.push({ role: 'assistant', content })
      if (reservation) pendingReservation.value = reservation
      scrollToBottom()
    }
  } finally {
    loading.value = false
  }
}

// 将 markdown 字符串转换为安全的 HTML 字符串
const parseMarkdown = (text) => {
  if (!text) return ''
  marked.setOptions({ breaks: true }) // 把 \n 转换成 <br>
  // 使用 marked 解析，然后用 DOMPurify 清理
  const rawHtml = marked.parse(text)
  return DOMPurify.sanitize(rawHtml)
}
</script>
