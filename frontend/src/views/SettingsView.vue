<script setup>
import { ref } from 'vue'
import { RouterLink } from 'vue-router'
import { getTheme, setTheme } from '@/services/theme'

const theme = ref(getTheme())

function chooseTheme(value) {
  theme.value = value
  setTheme(value)
}
</script>

<template>
  <main>
    <h1>Settings</h1>
    <div class="field">
      <label>Theme</label>
      <div class="menu-list">
        <label><input type="radio" value="system" v-model="theme" @change="chooseTheme('system')" /> System</label>
        <label><input type="radio" value="light" v-model="theme" @change="chooseTheme('light')" /> Light</label>
        <label><input type="radio" value="dark" v-model="theme" @change="chooseTheme('dark')" /> Dark</label>
      </div>
    </div>
    <p><RouterLink to="/">Home</RouterLink></p>
  </main>
</template>
