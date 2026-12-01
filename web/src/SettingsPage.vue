<script setup lang="ts">
import { computed } from 'vue'
import { settings, t } from './preferences'
import AppearanceSettings from './AppearanceSettings.vue'
import MemorySettings from './MemorySettings.vue'

const props = defineProps<{ section: 'appearance' | 'language' | 'memory' }>()
const pageTitle = computed(() => props.section === 'appearance' ? t('Appearance', '外观')
  : props.section === 'language' ? t('Language', '语言') : t('Personalized memory', '定制记忆'))
const pageDescription = computed(() => props.section === 'appearance'
  ? t('Customize colors and typography across the app.', '调整应用的颜色、字体和字号。')
  : props.section === 'language' ? t('Choose the language used throughout slothy.', '选择 slothy 所有界面的显示语言。')
  : t('Control how slothy uses your long-term memories.', '管理 slothy 如何使用和积累你的长期记忆。'))
</script>

<template>
  <main class="settings-page">
    <h1>{{ pageTitle }}</h1>
    <p class="settings-subtitle">{{ pageDescription }}</p>
    <div class="settings-form">
      <AppearanceSettings v-if="section === 'appearance'" />
      <section v-else-if="section === 'language'" class="setting">
        <div><h2 id="language-label">{{ t('Language', '语言') }}</h2><p>{{ t('Choose the display language for the app.', '选择应用的显示语言。') }}</p></div>
        <div class="setting-control">
          <select v-model="settings.language" class="disclosure-select" aria-labelledby="language-label">
            <option value="en" lang="en">English</option>
            <option value="zh-CN" lang="zh-CN">简体中文</option>
          </select>
        </div>
      </section>
      <MemorySettings v-else />
    </div>
  </main>
</template>
