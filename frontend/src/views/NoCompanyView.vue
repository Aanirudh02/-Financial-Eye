<script setup lang="ts">
import { RouterLink } from 'vue-router'
import EmptyState from '../components/EmptyState.vue'
import { useAuthStore } from '../stores/auth'

const auth = useAuthStore()
</script>

<template>
  <section class="card mx-auto mt-12 max-w-xl">
    <EmptyState
      v-if="auth.company"
      icon="building"
      title="You are all set"
      :text="`You are working in ${auth.company.name}.`"
    >
      <RouterLink to="/" class="btn btn-primary">Go to the dashboard</RouterLink>
    </EmptyState>
    <EmptyState
      v-else
      icon="building"
      title="No company yet"
      :text="`Your account is not a member of any company, so there is no data to show. Ask an admin of your company to add ${auth.user?.email} as a member.`"
    >
      <RouterLink v-if="auth.isSuperuser" to="/companies" class="btn btn-primary">
        Create a company
      </RouterLink>
    </EmptyState>
  </section>
</template>
