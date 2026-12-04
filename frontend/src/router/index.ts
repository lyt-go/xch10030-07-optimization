import { createRouter, createWebHistory } from 'vue-router'

import Overview from '@/views/Overview.vue'
import ExhibitionWorkflow from '@/views/ExhibitionWorkflow.vue'
import RestoreDashboard from '@/views/RestoreDashboard.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'overview', component: Overview },
    { path: '/dashboard', name: 'dashboard', component: RestoreDashboard },
    { path: '/exhibition-workflow', name: 'exhibition-workflow', component: ExhibitionWorkflow },
    { path: '/:moduleKey', name: 'module', component: WorkbenchView, props: true },
  ],
})

export default router
