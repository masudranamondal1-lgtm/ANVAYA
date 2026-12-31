<script lang="ts">
  import { call, download } from '../../lib/api';
  import { app, attempt, label, loadMethods, num, say, tr } from '../../lib/app.svelte';
  import { LEVELS } from '../../lib/labels';
  let id = $state('language');
  const m = $derived(app.methods[id] ?? Object.values(app.methods)[0]);
  async function add(e: Event & { currentTarget: HTMLInputElement }) {
    const input = e.currentTarget, f = input.files?.[0];
    if (!f) return;
    const text = await f.text();
    const got = await attempt(() => call<string>('add_method', { text }));
    input.value = '';
    if (!got) return;
    await loadMethods();
    id = got;
    say(tr("The method '{name}' can now be used.", { name: label(app.methods[got].name) }));
  }
</script>

<p class="muted">{tr('A method is a file. Download one, change its categories, give it a new id or version, and add it here.')}</p>
<div class="row">
  <label class="field" style="max-width: 20rem"><span>{tr('Method')}</span><select bind:value={id}>{#each Object.values(app.methods) as x (x.id)}<option value={x.id}>{label(x.name)}</option>{/each}</select></label>
  <button onclick={() => download('method_file', { method_id: m.id })}>{tr('Download this method')}</button>
  <label class="field"><span>{tr('Add a method file')}</span><input type="file" accept=".json" onchange={add} /></label>
</div>
<div><h2>{label(m.name)}</h2><p>{label(m.description)} <span class="muted">{num(m.version)}{m.mine ? ` · ${tr('yours')}` : ''}</span></p></div>
<table><thead><tr><th>{tr('What to mark')}</th><th>{tr('Level')}</th><th>{tr('Values')}</th></tr></thead>
  <tbody>{#each m.categories as c (c.key)}<tr><td><b>{label(c.name)}</b><p class="muted">{label(c.guide)}</p></td><td>{c.levels.map((l) => tr(LEVELS[l])).join(', ')}</td><td>{c.free ? tr('your own words') : c.values!.map((v) => label(v.name)).join(', ')}{#if c.suggest}<p class="muted">{tr('Suggested by a rule')}</p>{/if}</td></tr>{/each}</tbody></table>
<style>td:first-child { width: 40%; }</style>
