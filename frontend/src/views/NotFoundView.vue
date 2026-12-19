<script setup lang="ts">
import { RouterLink } from 'vue-router'
import EmptyState from '../components/EmptyState.vue'
</script>

<template>
  <section class="card mx-auto mt-12 max-w-xl">
    <EmptyState
      icon="search"
      title="There is no page here"
      text="The address may be mistyped, or the page has moved."
    >
      <RouterLink to="/" class="btn btn-primary">Go to the dashboard</RouterLink>
    </EmptyState>
  </section>
</template>
