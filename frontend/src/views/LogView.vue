<script setup>
import { onMounted, ref } from 'vue'
import { RouterLink } from 'vue-router'
import { api } from '@/services/api'

const loading = ref(true)
const dailyQuests = ref([])
const subQuestResults = ref([])
const mainQuests = ref([])

onMounted(async () => {
  try {
    const log = await api.getLog()
    dailyQuests.value = log.daily_quests
    subQuestResults.value = log.sub_quest_results
    mainQuests.value = log.main_quests
  } finally {
    loading.value = false
  }
})
</script>

<template>
  <main>
    <h1>Log</h1>
    <p v-if="loading" class="muted">Loading...</p>
    <template v-else>
      <p v-if="dailyQuests.length === 0" class="muted">No closed Daily Quests yet.</p>

      <section v-if="mainQuests.length">
        <h2>Main Quests</h2>
        <div v-for="mq in mainQuests" :key="mq.id" class="log-entry">
          <p>{{ mq.objective }} &mdash; <strong>{{ mq.status }}</strong></p>
        </div>
      </section>

      <section v-if="subQuestResults.length">
        <h2>Sub-Quests</h2>
        <div v-for="sq in subQuestResults" :key="sq.week_number + '-' + sq.gold_coins_sum" class="log-entry">
          <p>
            Week {{ sq.week_number }}: {{ sq.gold_coins_sum }} Gold Coins &rarr;
            {{ sq.platinum_coins_earned }} Platinum Coin(s){{ sq.hp_healed ? ', healed 1 HP' : '' }}
          </p>
        </div>
      </section>

      <section v-if="dailyQuests.length">
        <h2>Daily Quests</h2>
        <div v-for="dq in dailyQuests" :key="dq.id" class="log-entry">
          <p>Day {{ dq.day_number }} ({{ dq.date }}): {{ dq.mission_text || '(no mission recorded)' }}</p>
          <p class="muted">
            {{ dq.hp_damage_taken ? 'Failed — 1 HP damage' : `${dq.gold_coins_earned} Gold Coin(s)` }}
          </p>
        </div>
      </section>
    </template>
    <p><RouterLink to="/">Home</RouterLink></p>
  </main>
</template>
