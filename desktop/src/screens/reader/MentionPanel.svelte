<script lang="ts">
  import { untrack } from 'svelte';
  import { call } from '../../lib/api';
  import { attempt, categoryName, go, tr } from '../../lib/app.svelte';
  import EntityPicker from '../../parts/EntityPicker.svelte';
  let { id, onchanged }: { id: string; onchanged: (message?: string, undo?: () => unknown) => unknown } = $props();
  let m = $state<any>(null);
  let entity = $state<string | null>(null);
  let start = $state(0);
  let end = $state(0);
  $effect(() => { const mine = id; attempt(() => call('mention', { mention_id: mine })).then((r) => { if (r && untrack(() => id) === mine) { m = r; entity = r.entity_id; start = r.char_start; end = r.char_end; } }); });
  const chars = $derived(m ? Array.from(m.plain_text as string) : []);
  async function save() {
    const change = { ...(entity !== m.entity_id ? { entity_id: entity } : {}), ...(start !== m.char_start || end !== m.char_end ? { start, end } : {}) };
    if (await attempt(() => call('change_mention', { mention_id: id, ...change })) !== undefined) onchanged(tr('The annotation was changed.'));
  }
  async function remove() { if (await attempt(() => call('remove_mention', { mention_id: id })) !== undefined) onchanged(tr('The annotation was removed.'), () => call('remove_mention', { mention_id: id, restore: true })); }
</script>

{#if m}
  <div class="stack one">
    <div><h2 class="bn" lang="bn">{m.canonical_name}</h2><p class="muted">{categoryName(m.category)} · {tr('{count} places', { count: m.total })}</p></div>
    {#if m.note}<p>{m.note}</p>{/if}
    {#if m.place}<div><button onclick={() => go('old:page_spatial_analysis', { entity: m.entity_id })}>{tr('Show on the map')}</button></div>{/if}
    <details><summary>{tr('Change this annotation')}</summary>
      <div class="stack">
        <EntityPicker bind:value={entity} name={tr('Belongs to')} />
        <p class="bn">{chars.slice(Math.max(0, start - 25), start).join('')}<mark>{chars.slice(start, end).join('')}</mark>{chars.slice(end, end + 25).join('')}</p>
        <div class="line"><span class="muted">{tr('Start')}</span><button class="icon" onclick={() => (start = Math.max(0, start - 1))}>←</button><button class="icon" onclick={() => (start = Math.min(end - 1, start + 1))}>→</button>
          <span class="muted">{tr('End')}</span><button class="icon" onclick={() => (end = Math.max(start + 1, end - 1))}>←</button><button class="icon" onclick={() => (end = Math.min(chars.length, end + 1))}>→</button></div>
        <div><button class="main" onclick={save} disabled={!entity || (entity === m.entity_id && start === m.char_start && end === m.char_end)}>{tr('Save')}</button></div>
      </div></details>
    <div><button class="danger" onclick={remove}>{tr('Remove this annotation')}</button></div>
  </div>
{/if}

<style>.one { padding-right: 1.6rem; } details .stack { padding-top: .6rem; }</style>
