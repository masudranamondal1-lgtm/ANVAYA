<script lang="ts">
  import { call } from '../lib/api';
  import { app, attempt, label, say, tr } from '../lib/app.svelte';
  import type { Place } from '../lib/types';
  let { place, fixed, button = tr('Save mark'), withNote = true, onsaved }: { place: Place; fixed?: { method: string; category: string }; button?: string; withNote?: boolean; onsaved: (id: number) => unknown } = $props();

  // the last choices are kept, because a researcher usually marks one thing through a whole text
  let methodId = $state(sessionStorage.getItem('mark.method') ?? 'language');
  let categoryKey = $state(sessionStorage.getItem('mark.category') ?? '');
  let value = $state('');
  let note = $state('');
  let used = $state<string[]>([]);
  let busy = $state(false);
  const fits = $derived(Object.values(app.methods).filter((m) => m.categories.some((c) => c.levels.includes(place.level))));
  const method = $derived(app.methods[fixed?.method ?? ''] ?? fits.find((m) => m.id === methodId) ?? fits[0]);
  const cats = $derived(method?.categories.filter((c) => c.levels.includes(place.level)) ?? []);
  const cat = $derived(fixed ? method?.categories.find((c) => c.key === fixed.category) : (cats.find((c) => c.key === categoryKey) ?? cats[0]));
  const listId = $props.id();

  $effect(() => {
    if (method && cat && !fixed) { sessionStorage.setItem('mark.method', method.id); sessionStorage.setItem('mark.category', cat.key); }
    if (method && cat?.free) call('used_values', { method_id: method.id, category: cat.key }).then((v) => (used = v), () => {});
  });
  $effect(() => { if (cat?.values && !cat.values.some((v) => v.key === value)) value = ''; });

  async function save(v = value) {
    if (!method || !cat || !v.trim()) return;
    busy = true;
    const id = await attempt(() => call<number>('mark', { ...place, method_id: method.id, category: cat.key, value: v.trim(), note }));
    busy = false;
    if (id === undefined) return;
    note = '';
    if (cat.free) value = '';
    if (!fixed) say(tr('Mark saved.'));
    onsaved(id);
  }
</script>

<div class="stack">
  {#if !fixed}
    <div class="row">
      <label class="field"><span>{tr('Method')}</span>
        <select value={method?.id} onchange={(e) => { methodId = e.currentTarget.value; categoryKey = ''; value = ''; }}>
          {#each fits as m (m.id)}<option value={m.id}>{label(m.name)}</option>{/each}
        </select></label>
      <label class="field"><span>{tr('What to mark')}</span>
        <select value={cat?.key} onchange={(e) => { categoryKey = e.currentTarget.value; value = ''; }}>
          {#each cats as c (c.key)}<option value={c.key}>{label(c.name)}</option>{/each}
        </select></label>
    </div>
  {/if}
  {#if cat}
    {#if cat.guide}<p class="muted">{label(cat.guide)}</p>{/if}
    {#if cat.free}
      <label class="field"><span>{tr('Value')}</span><input bind:value list={listId} placeholder={tr('Write a value, or choose one used before')} onkeydown={(e) => e.key === 'Enter' && save()} /></label>
      <datalist id={listId}>{#each used as u (u)}<option value={u}></option>{/each}</datalist>
    {:else}
      <div class="values" role="radiogroup" aria-label={tr('Value')}>
        {#each cat.values ?? [] as v (v.key)}
          <button role="radio" aria-checked={value === v.key} class:on={value === v.key} onclick={() => (value = v.key)} ondblclick={() => save(v.key)}>{label(v.name)}</button>
        {/each}
      </div>
    {/if}
    {#if withNote}<label class="field"><span>{tr('Note (optional)')}</span><input bind:value={note} /></label>{/if}
    <div><button class="main" disabled={!value.trim() || busy} onclick={() => save()}>{button}</button></div>
  {/if}
</div>

<style>
  .values { display: flex; flex-wrap: wrap; gap: .35rem; }
  .values button { min-height: 1.9rem; padding: .2rem .65rem; border-radius: 99px; }
  .values .on { background: var(--accent-soft); border-color: var(--accent); color: var(--accent-text); font-weight: 500; }
</style>
