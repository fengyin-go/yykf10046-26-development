import { createRouter, createWebHistory } from 'vue-router'

import Overview from '@/views/Overview.vue'
import TakeoverConsole from '@/views/TakeoverConsole.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'overview', component: Overview },
    // 固定路径须排在动态 :moduleKey 之前，否则会被通用工作台抢先匹配。
    { path: '/takeover', name: 'takeover', component: TakeoverConsole },
    { path: '/:moduleKey', name: 'module', component: WorkbenchView, props: true },
  ],
})

export default router
