<script lang="ts">
  import { app, categoryName, tr } from '../lib/app.svelte';
  let { value = $bindable() }: { value: { id?: number; name?: string } } = $props();
  const sorted = $derived([...app.categories].sort((a, b) => categoryName(a.name).localeCompare(categoryName(b.name))));
</script>

<label class="field"><span>{tr('Category')}</span>
  <select value={value.name !== undefined ? 'new' : (value.id ?? '')} onchange={(e) => { const v = e.currentTarget.value; value = v === 'new' ? { name: '' } : { id: +v }; }}>
    <option value="" disabled>{tr('Choose')}</option>
    {#each sorted as c (c.id)}<option value={c.id}>{categoryName(c.name)}</option>{/each}
    <option value="new">{tr('+ New category')}</option>
  </select>
</label>
{#if value.name !== undefined}
  <label class="field"><span>{tr('Name of the new category')}</span><input value={value.name} oninput={(e) => (value = { name: e.currentTarget.value })} /></label>
{/if}
