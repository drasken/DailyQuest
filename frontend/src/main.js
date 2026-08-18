import './assets/main.css'

import { createApp } from 'vue'
import App from './App.vue'
import router from './router'
import { applyStoredTheme } from './services/theme'

applyStoredTheme()

const app = createApp(App)

app.use(router)

app.mount('#app')
