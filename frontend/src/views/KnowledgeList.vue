<script setup lang="ts">
import { onActivated, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { listKnowledge, listProjects } from '../api/client'
import type { KnowledgeItem, Project } from '../types'
import { fmtTime, TYPE_LABELS } from '../types'

// Named so App.vue's <KeepAlive> can keep this page alive.
defineOptions({ name: 'KnowledgeList' })

const route = useRoute()
const router = useRouter()
const items = ref<KnowledgeItem[]>([])
const projects = ref<Project[]>([])
const type = ref('')
const tag = ref('')
const project = ref<number | ''>('')
const error = ref('')
const loading = ref(false)
let restored = false

async function load() {
  loading.value = true
  try {
    const [k] = await Promise.all([
      listKnowledge({
        type: type.value || undefined,
        tag: tag.value || undefined,
        project_id: project.value === '' ? null : Number(project.value),
      }),
      listProjects().then((p) => (projects.value = p)).catch(() => undefined),
    ])
    items.value = k
    error.value = ''
  } catch (e) {
    error.value = e instanceof Error ? e.message : String(e)
  } finally {
    loading.value = false
  }
}

// A filter change is written to the address bar, so a reload or a link
// brings the same filtered list back.
function applyFilters() {
  const query: Record<string, string> = {}
  if (type.value) query.type = type.value
  if (tag.value) query.tag = tag.value
  if (project.value !== '') query.project = String(project.value)
  router.replace({ query })
  load()
}

// First visit: take the filters from the address bar. Coming back from an
// item: keep the filters and refresh in place, so edits and deletions show
// up without losing the scroll position.
onActivated(() => {
  if (!restored) {
    restored = true
    type.value = typeof route.query.type === 'string' ? route.query.type : ''
    tag.value = typeof route.query.tag === 'string' ? route.query.tag : ''
    const p = Number(route.query.project)
    project.value = route.query.project && Number.isFinite(p) ? p : ''
  }
  load()
})
</script>

<template>
  <h1>知识</h1>
  <div class="card" style="display:flex;gap:8px;flex-wrap:wrap;">
    <select v-model="type" @change="applyFilters" style="max-width:130px">
      <option value="">全部类型</option>
      <option value="text">文本</option>
      <option value="voice">语音</option>
      <option value="screenshot">截图</option>
      <option value="project_note">项目进展</option>
    </select>
    <input v-model="tag" @keyup.enter="applyFilters" placeholder="标签过滤" style="max-width:140px" />
    <select v-model="project" @change="applyFilters" style="max-width:150px">
      <option value="">全部项目</option>
      <option v-for="p in projects" :key="p.id" :value="p.id">{{ p.name }}</option>
    </select>
    <button class="btn small" @click="applyFilters">{{ loading ? '加载中…' : '过滤' }}</button>
  </div>
  <div v-if="error" class="error-bar">{{ error }}</div>
  <div v-if="!items.length && !loading" class="empty">没有符合条件的知识</div>
  <RouterLink v-for="k in items" :key="k.id" :to="`/knowledge/${k.id}`" class="item">
    <div class="title-row">
      <span class="badge" :class="`type-${k.type}`">{{ TYPE_LABELS[k.type] || k.type }}</span>
      <span class="title">{{ k.title }}</span>
      <span v-for="t in k.tags" :key="t" class="tag">{{ t }}</span>
    </div>
    <div v-if="k.content_preview" class="preview">{{ k.content_preview }}</div>
    <div class="meta">
      {{ fmtTime(k.updated_at) }}
      <template v-if="k.project_name"> · {{ k.project_name }}</template>
      <template v-if="k.attachments.length"> · {{ k.attachments.length }} 个附件</template>
    </div>
  </RouterLink>
</template>
