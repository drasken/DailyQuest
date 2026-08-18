<script setup>
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { api } from '@/services/api'

const router = useRouter()

const characterName = ref('')
const characterDescription = ref('')
const objective = ref('')
const majorAward = ref('')
const minorAward = ref('')
const error = ref('')
const submitting = ref(false)

async function submit() {
  error.value = ''
  submitting.value = true
  try {
    await api.createMainQuest({
      character_name: characterName.value,
      character_description: characterDescription.value,
      objective: objective.value,
      major_award: majorAward.value,
      minor_award: minorAward.value,
    })
    router.push('/quest')
  } catch (e) {
    error.value = e.message
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <main>
    <h1>New Main Quest</h1>
    <form @submit.prevent="submit">
      <div class="field">
        <label for="character-name">Character name</label>
        <input id="character-name" type="text" v-model="characterName" required />
      </div>
      <div class="field">
        <label for="character-description">Character description</label>
        <textarea id="character-description" v-model="characterDescription" rows="3"></textarea>
      </div>
      <div class="field">
        <label for="objective">Main Quest objective</label>
        <textarea id="objective" v-model="objective" rows="3" required></textarea>
      </div>
      <div class="field">
        <label for="major-award">Major Award</label>
        <input id="major-award" type="text" v-model="majorAward" required />
      </div>
      <div class="field">
        <label for="minor-award">Minor Award</label>
        <input id="minor-award" type="text" v-model="minorAward" required />
      </div>
      <p v-if="error" class="muted">{{ error }}</p>
      <button type="submit" :disabled="submitting">Begin</button>
    </form>
  </main>
</template>
