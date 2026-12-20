import { createRouter, createWebHistory } from 'vue-router'
import { setUnauthorizedHandler } from '../api/client'
import { useAuthStore } from '../stores/auth'
import BankView from '../views/BankView.vue'
import CompaniesView from '../views/CompaniesView.vue'
import DashboardView from '../views/DashboardView.vue'
import AlertDetailView from '../views/AlertDetailView.vue'
import AssistantView from '../views/AssistantView.vue'
import DetectionView from '../views/DetectionView.vue'
import ForecastView from '../views/ForecastView.vue'
import ImportView from '../views/ImportView.vue'
import InvestigationView from '../views/InvestigationView.vue'
import InvoiceDetailView from '../views/InvoiceDetailView.vue'
import InvoiceFormView from '../views/InvoiceFormView.vue'
import InvoicesView from '../views/InvoicesView.vue'
import LoginView from '../views/LoginView.vue'
import NoCompanyView from '../views/NoCompanyView.vue'
import NotFoundView from '../views/NotFoundView.vue'
import PartiesView from '../views/PartiesView.vue'
import PartyDetailView from '../views/PartyDetailView.vue'
import PaymentDetailView from '../views/PaymentDetailView.vue'
import PaymentFormView from '../views/PaymentFormView.vue'
import PaymentsView from '../views/PaymentsView.vue'
import ReportView from '../views/ReportView.vue'
import ReportsView from '../views/ReportsView.vue'

declare module 'vue-router' {
  interface RouteMeta {
    public?: boolean
    /** Only analysts and admins of the current company may open the page (forms). */
    writer?: boolean
    /** The page works without a current company (company admin, the "no company" page). */
    anyCompany?: boolean
  }
}

export const router = createRouter({
  history: createWebHistory(),
  // a new page starts at the top, Back returns to where you were; a filter change stays put
  scrollBehavior: (to, from, saved) => saved ?? (to.path === from.path ? false : { top: 0 }),
  routes: [
    { path: '/login', name: 'login', component: LoginView, meta: { public: true } },
    { path: '/', name: 'home', component: DashboardView },
    { path: '/invoices', name: 'invoices', component: InvoicesView },
    {
      path: '/invoices/new',
      name: 'invoice-new',
      component: InvoiceFormView,
      meta: { writer: true },
    },
    { path: '/invoices/:id(\\d+)', name: 'invoice', component: InvoiceDetailView },
    // editing is a dialog on the invoice's page; old links still lead there
    { path: '/invoices/:id(\\d+)/edit', redirect: (to) => `/invoices/${to.params.id}` },
    { path: '/payments', name: 'payments', component: PaymentsView },
    {
      path: '/payments/new',
      name: 'payment-new',
      component: PaymentFormView,
      meta: { writer: true },
    },
    { path: '/payments/:id(\\d+)', name: 'payment', component: PaymentDetailView },
    { path: '/bank', name: 'bank', component: BankView },
    { path: '/detection', name: 'detection', component: DetectionView },
    { path: '/investigation', name: 'investigation', component: InvestigationView },
    { path: '/investigation/:id(\\d+)', name: 'alert', component: AlertDetailView },
    { path: '/investigation/:id(\\d+)/report', name: 'alert-report', component: ReportView },
    { path: '/assistant', name: 'assistant', component: AssistantView },
    { path: '/forecast', name: 'forecast', component: ForecastView },
    // any member may read and export; the report is the last part of the address
    { path: '/reports/:name?', name: 'reports', component: ReportsView },
    { path: '/parties', name: 'parties', component: PartiesView },
    { path: '/parties/:id(\\d+)', name: 'party', component: PartyDetailView },
    { path: '/import', name: 'import', component: ImportView },
    { path: '/companies', name: 'companies', component: CompaniesView, meta: { anyCompany: true } },
    {
      path: '/no-company',
      name: 'no-company',
      component: NoCompanyView,
      meta: { anyCompany: true },
    },
    { path: '/:rest(.*)*', name: 'not-found', component: NotFoundView, meta: { anyCompany: true } },
  ],
})

router.beforeEach(async (to) => {
  const auth = useAuthStore()
  const signedIn = await auth.restore()
  if (to.meta.public) return signedIn && to.name === 'login' ? { name: 'home' } : true
  if (!signedIn) return { name: 'login', query: { redirect: to.fullPath } }
  if (!auth.company && !to.meta.anyCompany) return { name: 'no-company' }
  if (to.name === 'companies' && !auth.canManageCompanies) return { name: 'home' }
  return to.meta.writer && !auth.canWrite ? { name: 'home' } : true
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
