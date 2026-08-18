<script setup>
import { onMounted, ref } from 'vue'
import { RouterLink } from 'vue-router'
import { api } from '@/services/api'

const loading = ref(true)
const error = ref('')
const character = ref(null)
const mainQuest = ref(null)
const dailyQuest = ref(null)
const weekGoldCoins = ref(0)
const closing = ref(false)
const closeResult = ref(null)
const questEnded = ref(false)

async function load() {
  loading.value = true
  try {
    const active = await api.getActiveMainQuest()
    if (active === null) {
      questEnded.value = true
      return
    }
    character.value = active.character
    mainQuest.value = active.main_quest
    dailyQuest.value = active.daily_quest
    weekGoldCoins.value = active.current_week_gold_coins
  } finally {
    loading.value = false
  }
}

onMounted(load)

async function saveMission() {
  await api.updateDailyQuest(dailyQuest.value.id, { mission_text: dailyQuest.value.mission_text })
}

async function saveTask(task) {
  await api.updateTask(task.id, { text: task.text, completed: task.completed })
}

async function closeDay() {
  closing.value = true
  error.value = ''
  try {
    const result = await api.closeDailyQuest(dailyQuest.value.id)
    closeResult.value = result
    character.value = { ...character.value, hp: result.character_hp }
    if (result.next_daily_quest) {
      dailyQuest.value = result.next_daily_quest
      weekGoldCoins.value = weekGoldCoins.value + result.gold_coins_earned
    } else {
      questEnded.value = true
    }
  } catch (e) {
    error.value = e.message
  } finally {
    closing.value = false
  }
}

function dismissResult() {
  closeResult.value = null
}
</script>

<template>
  <main>
    <p v-if="loading" class="muted">Loading...</p>

    <template v-else-if="questEnded">
      <h1>Main Quest concluded</h1>
      <template v-if="closeResult && closeResult.is_dead">
        <p>Your PC has died. The Main Quest has failed.</p>
      </template>
      <template v-else-if="closeResult && closeResult.main_quest_result">
        <p v-if="closeResult.main_quest_result.success">
          Success! You leveled up{{ closeResult.main_quest_result.award ? `, earning your ${closeResult.main_quest_result.award === 'major' ? 'Major' : 'Minor'} Award` : '' }}.
        </p>
        <p v-else>The Main Quest ended without enough Platinum Coins to succeed.</p>
      </template>
      <p><RouterLink to="/quest/new">Start a new Main Quest</RouterLink></p>
      <p><RouterLink to="/">Home</RouterLink></p>
    </template>

    <template v-else>
      <h1>{{ character.name }} &mdash; Day {{ dailyQuest.day_number }}</h1>
      <p class="muted">Damage taken: {{ character.hp }}/3 &middot; Level {{ character.level }} &middot; Gold Coins this week: {{ weekGoldCoins }}</p>

      <div v-if="closeResult" class="field">
        <p>
          {{ closeResult.hp_damage_taken ? 'Took 1 HP damage.' : `Earned ${closeResult.gold_coins_earned} Gold Coin(s).` }}
        </p>
        <p v-if="closeResult.sub_quest_result">
          Sub-Quest complete: +{{ closeResult.sub_quest_result.platinum_coins_earned }} Platinum Coin(s){{ closeResult.sub_quest_result.hp_healed ? ', 1 HP healed' : '' }}.
        </p>
        <button type="button" @click="dismissResult">Continue</button>
      </div>

      <template v-else>
        <div class="field">
          <label for="mission">Today's mission</label>
          <textarea
            id="mission"
            v-model="dailyQuest.mission_text"
            rows="2"
            @change="saveMission"
            placeholder="What is today's scene?"
          ></textarea>
        </div>

        <div v-for="task in dailyQuest.tasks" :key="task.id" class="task-row">
          <input type="checkbox" v-model="task.completed" @change="saveTask(task)" />
          <input type="text" v-model="task.text" @change="saveTask(task)" placeholder="Task" />
        </div>

        <p v-if="error" class="muted">{{ error }}</p>
        <button type="button" @click="closeDay" :disabled="closing">Close Day</button>
      </template>
    </template>

    <p><RouterLink to="/">Home</RouterLink></p>
  </main>
</template>
