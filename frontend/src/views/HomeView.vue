<script setup>
import { RouterLink } from 'vue-router'
</script>

<template>
  <main class="start-screen">
    <h1>DailyQuestRPG</h1>
    <nav class="start-menu">
      <RouterLink to="/quest/new" class="menu-button">New Main Quest</RouterLink>
      <RouterLink to="/quest" class="menu-button">Continue Main Quest</RouterLink>
      <RouterLink to="/log" class="menu-button">Log</RouterLink>
      <RouterLink to="/settings" class="menu-button">Settings</RouterLink>
      <RouterLink to="/about" class="menu-button">About</RouterLink>
    </nav>
  </main>
</template>

<style scoped>
.start-screen {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 2rem;
  padding-top: 3rem;
}

.start-menu {
  display: flex;
  flex-direction: column;
  gap: 0.75rem;
  width: 100%;
}

.menu-button {
  display: block;
  text-align: center;
  padding: 0.75rem;
  border: 1px solid var(--color-border);
  border-radius: 0.5rem;
}
</style>
