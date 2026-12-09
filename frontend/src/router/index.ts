import { createRouter, createWebHistory } from 'vue-router'
import { setUnauthorizedHandler } from '../api/client'
import { useAuthStore } from '../stores/auth'
import HomeView from '../views/HomeView.vue'
import LoginView from '../views/LoginView.vue'

declare module 'vue-router' {
  interface RouteMeta {
    public?: boolean
  }
}

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/login', name: 'login', component: LoginView, meta: { public: true } },
    { path: '/', name: 'home', component: HomeView },
  ],
})

router.beforeEach(async (to) => {
  const auth = useAuthStore()
  const signedIn = await auth.restore()
  if (to.meta.public) return signedIn && to.name === 'login' ? { name: 'home' } : true
  return signedIn ? true : { name: 'login', query: { redirect: to.fullPath } }
})

// A token that expires mid-session sends the user back to sign in.
// On page load the route guard handles a stale token instead.
setUnauthorizedHandler(() => {
  const auth = useAuthStore()
  if (!auth.isSignedIn) return
  auth.logout()
  const current = router.currentRoute.value
  if (!current.meta.public) {
    router.replace({ name: 'login', query: { redirect: current.fullPath, expired: '1' } })
  }
})
