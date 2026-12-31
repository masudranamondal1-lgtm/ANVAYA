<script lang="ts">
  import { onMount, untrack } from 'svelte';
  import { call } from '../../lib/api';
  import { app, attempt, label, num, openPassage, scopeDocs, tr, valueName } from '../../lib/app.svelte';
  import { LEVELS } from '../../lib/labels';
  import MarkForm from '../../parts/MarkForm.svelte';
  import Quote from '../../parts/Quote.svelte';

  let list = $state<any[]>([]);
  let id = $state<number | null>(null);
  let making = $state(false);
  let form = $state({ name: '', level: 'sentence', size: 100, seed: 1 });
  let what = $state(sessionStorage.getItem('sample.what') ?? 'grammar/sentence_type');
  let r = $state<any>(null);
  const s = $derived(list.find((x) => x.sample_id === id));
  const options = $derived(s ? Object.values(app.methods).flatMap((m) => m.categories.filter((c) => c.levels.includes(s.level)).map((c) => ({ key: `${m.id}/${c.key}`, name: `${label(m.name)} › ${label(c.name)}` }))) : []);
  const chosen = $derived(options.some((o) => o.key === what) ? what : options[0]?.key);
  const [method, category] = $derived((chosen ?? '/').split('/'));

  const load = async () => { list = (await attempt(() => call('samples'))) ?? []; if (!list.length) making = true; id ??= list[0]?.sample_id ?? null; };
  onMount(load);
  async function show() { if (s && chosen) r = await attempt(() => call('sample', { sample_id: s.sample_id, method_id: method, category })) ?? null; }
  $effect(() => { s?.sample_id; chosen; sessionStorage.setItem('sample.what', chosen ?? ''); untrack(show); });
  async function draw() { const n = await attempt(() => call('draw_sample', { ...$state.snapshot(form), doc_ids: scopeDocs() })); if (n !== undefined) { id = n; making = false; await load(); } }
  const pct = (x: number) => num(Math.round(x * 100));
</script>

<p class="muted">{tr('A large corpus cannot be marked by hand. Draw a random sample, mark it, and see what it says about the whole and how sure that is.')}</p>
{#if making}
  <form class="card row" onsubmit={(e) => { e.preventDefault(); draw(); }}>
    <label class="field"><span>{tr('Name')}</span><input bind:value={form.name} /></label>
    <label class="field"><span>{tr('Made of')}</span><select bind:value={form.level}>{#each ['sentence', 'paragraph'] as l (l)}<option value={l}>{tr(LEVELS[l])}</option>{/each}</select></label>
    <label class="field"><span>{tr('How many')}</span><input type="number" min="1" max="5000" bind:value={form.size} /></label>
    <label class="field"><span>{tr('Number to repeat it by')}</span><input type="number" min="0" bind:value={form.seed} /></label>
    <button class="main">{tr('Draw')}</button>{#if list.length}<button type="button" onclick={() => (making = false)}>{tr('Cancel')}</button>{/if}
  </form>
{:else}<div><button onclick={() => (making = true)}>{tr('Draw a new sample')}</button></div>{/if}

{#if s}
  <div class="row">
    <label class="field"><span>{tr('Sample')}</span><select bind:value={id}>{#each list as x (x.sample_id)}<option value={x.sample_id}>{x.name} · {num(x.size)}</option>{/each}</select></label>
    <label class="field"><span>{tr('What to mark')}</span><select value={chosen} onchange={(e) => (what = e.currentTarget.value)}>{#each options as o (o.key)}<option value={o.key}>{o.name}</option>{/each}</select></label>
  </div>
{/if}
{#if s && r}
  <div><progress max={r.size} value={r.marked}></progress><p class="muted">{tr('{marked} of {size} marked, drawn from {population}', { marked: r.marked, size: r.size, population: r.population })}</p></div>
  {#if r.missing}<p class="note check">{tr('{count} places of the sample are gone from the text.', { count: r.missing })}</p>{/if}
  {#if r.unit}
    <div class="card stack">
      <Quote hit={r.unit} />
      <p class="muted">{r.unit.title} <button class="quiet" onclick={() => openPassage(r.unit.doc_id, r.unit.passage_id)}>{tr('Show')}</button></p>
      {#key r.unit.unit_id + chosen}<MarkForm place={{ doc_id: r.unit.doc_id, passage_id: r.unit.passage_id, level: r.unit.level, start: r.unit.start, end: r.unit.end }} fixed={{ method, category }} withNote={false} button={tr('Save and go to the next')} onsaved={show} />{/key}
    </div>
  {/if}
  {#if r.rows.length}
    <table><thead><tr><th>{tr('Value')}</th><th>{tr('Places')}</th><th>{tr('Share')}</th><th>{tr('Likely range in the whole')}</th></tr></thead>
      <tbody>{#each r.rows as x (x.value)}<tr><td>{valueName(method, category, x.value)}</td><td>{num(x.count)}</td><td>{pct(x.share)}%</td><td>{pct(x.low)}–{pct(x.high)}%</td></tr>{/each}</tbody></table>
    {#if r.marked < r.size}<p class="muted">{tr('The sample is not finished, so these shares may still change.')}</p>{/if}
  {/if}
{/if}

<style>progress { width: 100%; accent-color: var(--accent); } .quiet { min-height: 0; padding-block: 0; }</style>
