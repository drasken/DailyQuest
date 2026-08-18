<script setup>
import { onMounted, ref } from 'vue'
import { RouterLink } from 'vue-router'
import { api } from '@/services/api'

const loading = ref(true)
const hasActiveQuest = ref(false)

onMounted(async () => {
  try {
    const active = await api.getActiveMainQuest()
    hasActiveQuest.value = active !== null
  } finally {
    loading.value = false
  }
})
</script>

<template>
  <main>
    <h1>DailyQuestRPG</h1>
    <p v-if="loading" class="muted">Loading...</p>
    <ul v-else class="menu-list">
      <li v-if="hasActiveQuest"><RouterLink to="/quest">Continue Main Quest</RouterLink></li>
      <li v-else><RouterLink to="/quest/new">Start New Main Quest</RouterLink></li>
      <li><RouterLink to="/log">Log</RouterLink></li>
      <li><RouterLink to="/settings">Settings</RouterLink></li>
      <li><RouterLink to="/about">About</RouterLink></li>
    </ul>
  </main>
</template>
