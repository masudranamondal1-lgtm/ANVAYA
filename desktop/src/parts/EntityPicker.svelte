<script lang="ts">
  import { app, categoryName, num, tr } from '../lib/app.svelte';
  let { value = $bindable(null), name = tr('Entity'), exclude = null }: { value: string | null; name?: string; exclude?: string | null } = $props();
  let open = $state(false);
  let text = $state('');
  let at = $state(0);
  const id = $props.id();
  const chosen = $derived(app.entities.find((e) => e.id === value));
  const found = $derived.by(() => {
    const q = text.trim().toLowerCase().normalize('NFC');
    return app.entities.filter((e) => e.id !== exclude && (!q || e.name.toLowerCase().normalize('NFC').includes(q))).sort((a, b) => b.mentions - a.mentions).slice(0, 60);
  });
  function pick(eid: string) { value = eid; open = false; text = ''; }
  function key(e: KeyboardEvent) {
    if (e.key === 'ArrowDown') { open = true; at = Math.min(at + 1, found.length - 1); e.preventDefault(); }
    else if (e.key === 'ArrowUp') { at = Math.max(at - 1, 0); e.preventDefault(); }
    else if (e.key === 'Enter' && open && found[at]) { pick(found[at].id); e.preventDefault(); }
    else if (e.key === 'Escape' && open) { open = false; e.stopPropagation(); }
  }
</script>

<div class="field picker">
  <label for={id} class="muted">{name}</label>
  <input {id} role="combobox" aria-expanded={open} aria-controls="{id}-list" aria-activedescendant={open && found[at] ? `${id}-${at}` : undefined} autocomplete="off"
    value={open ? text : (chosen?.name ?? '')} placeholder={tr('Type to search')} onfocus={() => { open = true; text = ''; at = 0; }} onblur={() => (open = false)}
    oninput={(e) => { text = e.currentTarget.value; open = true; at = 0; }} onkeydown={key} />
  {#if open}
    <ul id="{id}-list" role="listbox">
      {#each found as e, i (e.id)}
        <li id="{id}-{i}" role="option" aria-selected={i === at} onmousedown={(ev) => { ev.preventDefault(); pick(e.id); }}>
          <span>{e.name}</span><span class="muted">{categoryName(e.category)} · {num(e.mentions)}×</span>
        </li>
      {:else}<li class="muted">{tr('Nothing found')}</li>{/each}
    </ul>
  {/if}
</div>

<style>
  .picker { position: relative; }
  label { font-size: .85rem; }
  ul { position: absolute; top: 100%; left: 0; right: 0; z-index: 20; margin: 2px 0 0; padding: .25rem; list-style: none; max-height: 17rem; overflow: auto; background: var(--card); border: 1px solid var(--rule-strong); border-radius: 6px; box-shadow: 0 6px 20px #0003; }
  li { padding: .3rem .5rem; border-radius: 4px; display: flex; justify-content: space-between; gap: .8rem; cursor: pointer; }
  li[aria-selected='true'], li[role='option']:hover { background: var(--accent-soft); }
</style>
