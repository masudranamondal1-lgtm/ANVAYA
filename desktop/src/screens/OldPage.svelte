<script lang="ts">
  import { onMount } from 'svelte';
  import { oldPages } from '../lib/api';
  import { app, go, loadEntities, loadLibrary, tr } from '../lib/app.svelte';
  let { name }: { name: string } = $props();
  let address = $state('');
  let failed = $state('');
  let shown = $state(false);

  function heard(e: MessageEvent) {
    if (!address || e.origin !== address || e.data?.anvaya !== 'open') return;
    go(String(e.data.page), { doc: e.data.doc ?? undefined, pid: e.data.pid ?? undefined });
  }
  onMount(() => {
    oldPages().then((a) => (address = a), (e) => (failed = e.message));
    // these pages change entities, categories and texts too
    return () => { loadEntities().catch(() => {}); loadLibrary().catch(() => {}); };
  });
</script>

<svelte:window onmessage={heard} />
<div class="old">
  {#if failed}<div class="screen"><p class="note bad">{failed}</p></div>
  {:else}
    {#if !shown}<p class="wait muted" role="status">{tr('Opening. The first time takes a few seconds.')}</p>{/if}
    {#if address}<iframe src="{address}/{name}{app.params.entity ? `?entity=${encodeURIComponent(app.params.entity)}` : ''}" title="ANVAYA" onload={() => (shown = true)} allow="fullscreen; clipboard-write"></iframe>{/if}
  {/if}
</div>

<style>
  .old { height: 100%; position: relative; }
  iframe { width: 100%; height: 100%; border: 0; }
  .wait { position: absolute; inset: 40% 0 auto; text-align: center; }
</style>
