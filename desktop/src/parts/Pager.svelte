<script lang="ts">
  import ChevronLeft from '@lucide/svelte/icons/chevron-left';
  import ChevronRight from '@lucide/svelte/icons/chevron-right';
  import { num, tr } from '../lib/app.svelte';
  let { page = $bindable(1), pages, onchange }: { page: number; pages: number; onchange?: () => void } = $props();
  function to(n: number) {
    const v = Math.min(Math.max(1, Math.round(n) || 1), pages);
    if (v !== page) { page = v; onchange?.(); }
  }
</script>

{#if pages > 1}
  <div class="line pager">
    <button class="icon" onclick={() => to(page - 1)} disabled={page <= 1} aria-label={tr('Previous page')} title={tr('Previous page')}><ChevronLeft size={17} /></button>
    <input type="number" min="1" max={pages} value={page} onchange={(e) => to(+e.currentTarget.value)} aria-label={tr('Page')} />
    <span class="muted">/ {num(pages)}</span>
    <button class="icon" onclick={() => to(page + 1)} disabled={page >= pages} aria-label={tr('Next page')} title={tr('Next page')}><ChevronRight size={17} /></button>
  </div>
{/if}

<style>input { width: 4.4rem; } .pager { flex-wrap: nowrap; gap: .35rem; }</style>
