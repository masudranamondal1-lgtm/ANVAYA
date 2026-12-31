<script lang="ts">
  import { onMount, untrack } from 'svelte';
  import { call, download } from '../../lib/api';
  import { app, attempt, featureName, label, num, openPassage, say, scopeDocs, tr, valueName } from '../../lib/app.svelte';
  import { BASES, BY, DECISIONS, GROUPS } from '../../lib/labels';
  import Pager from '../../parts/Pager.svelte';
  import Quote from '../../parts/Quote.svelte';

  type What = { method_id: string; category: string; value: string };
  const SIZE = 15;
  const kept = JSON.parse(sessionStorage.getItem('pattern') ?? '{}');
  let what = $state<What>(kept.what ?? { method_id: 'verb', category: 'voice', value: '' });
  let near = $state<What | null>(kept.near ?? null);
  let group = $state<string>(kept.group ?? 'document');
  let base = $state<string>(kept.base ?? 'words');
  let decisions = $state<string[]>(kept.decisions ?? ['accepted']);
  let result = $state<any>(null);
  let page = $state(1);
  let name = $state('');
  let saved = $state<any[]>([]);
  let used = $state<Record<string, string[]>>({});
  let turn = 0;

  const spec = $derived({ ...what, value: what.value || null, near: near ? { ...near, value: near.value || null } : null, group, base, decisions, doc_ids: scopeDocs() });
  async function run(first = true) {
    if (first) page = 1;
    const mine = ++turn;
    const r = await attempt(() => call('pattern', { spec, offset: (page - 1) * SIZE, limit: SIZE }));
    if (mine === turn && r) result = r;
  }
  $effect(() => { spec; sessionStorage.setItem('pattern', JSON.stringify({ what, near, group, base, decisions })); untrack(() => run()); });
  $effect(() => { for (const w of [what, near]) if (w) { const k = `${w.method_id}/${w.category}`; if (!untrack(() => used[k])) call('used_values', { method_id: w.method_id, category: w.category }).then((v) => (used[k] = v), () => {}); } });
  const loadSaved = async () => { saved = (await attempt(() => call('patterns'))) ?? []; };
  onMount(loadSaved);
  async function keep() { if (await attempt(() => call('save_pattern', { name, spec })) !== undefined) { name = ''; say(tr('Pattern kept. Use it as evidence for a claim.')); loadSaved(); } }
  const max = $derived(Math.max(...(result?.rows ?? []).map((r: any) => r.rate), 0.0001));
  const groupName = (g: string) => (group === 'value' ? valueName(what.method_id, what.category, g) : g);
</script>

{#snippet picker(w: What, set: (w: What) => void)}
  {@const m = app.methods[w.method_id]}
  <label class="field"><span>{tr('Method')}</span><select value={w.method_id} onchange={(e) => { const id = e.currentTarget.value; set({ method_id: id, category: app.methods[id].categories[0].key, value: '' }); }}>{#each Object.values(app.methods) as x (x.id)}<option value={x.id}>{label(x.name)}</option>{/each}</select></label>
  <label class="field"><span>{tr('What is marked')}</span><select value={w.category} onchange={(e) => set({ ...w, category: e.currentTarget.value, value: '' })}>{#each m?.categories ?? [] as c (c.key)}<option value={c.key}>{label(c.name)}</option>{/each}</select></label>
  <label class="field"><span>{tr('Value')}</span><select value={w.value} onchange={(e) => set({ ...w, value: e.currentTarget.value })}><option value="">{tr('Any value')}</option>{#each used[`${w.method_id}/${w.category}`] ?? [] as v (v)}<option value={v}>{valueName(w.method_id, w.category, v)}</option>{/each}</select></label>
{/snippet}

<div class="row">{@render picker(what, (w) => (what = w))}</div>
<label class="check"><input type="checkbox" checked={!!near} onchange={(e) => (near = e.currentTarget.checked ? { method_id: 'voice', category: 'speech', value: '' } : null)} />{tr('Only where another mark stands in the same place')}</label>
{#if near}<div class="row">{@render picker(near, (w) => (near = w))}</div>{/if}
<div class="row">
  <label class="field"><span>{tr('Compare by')}</span><select bind:value={group}>{#each Object.entries(GROUPS) as [k, v] (k)}<option value={k}>{tr(v)}</option>{/each}</select></label>
  <label class="field"><span>{tr('Rate')}</span><select bind:value={base}>{#each Object.entries(BASES) as [k, v] (k)}<option value={k}>{tr(v)}</option>{/each}</select></label>
  <div class="field" style="flex: 2"><span>{tr('Count what is')}</span><div class="line" style="min-height: 2.2rem">{#each Object.entries(DECISIONS) as [k, v] (k)}<label class="check"><input type="checkbox" value={k} bind:group={decisions} />{tr(v)}</label>{/each}</div></div>
</div>

{#if result && !result.total}<p class="note">{tr('Nothing is marked this way yet. Suggestions count only if you also choose Not decided.')}</p>
{:else if result}
  <h2>{tr('{count} place(s)', { count: result.total })}</h2>
  {#if result.by_rule}<p class="note check">{tr('{count} of these come from rules and have not been checked by you.', { count: result.by_rule })}</p>{/if}
  <table class="bars"><thead><tr><th>{tr(GROUPS[group])}</th><th class="r">{tr('Places')}</th><th>{tr(BASES[base])}</th></tr></thead><tbody>
    {#each result.rows.slice(0, 200) as r (r.group)}<tr><td>{groupName(r.group)}</td><td class="r">{num(r.count)}</td><td class="bar"><div style="width: {(r.rate / max) * 78}%"></div><span>{num(r.rate.toFixed(1))}</span></td></tr>{/each}
  </tbody></table>
  <div class="row">
    <label class="field" style="max-width: 22rem"><span>{tr('Name, to keep this pattern as evidence')}</span><input bind:value={name} /></label><button onclick={keep} disabled={!name.trim()}>{tr('Keep pattern')}</button>
    <button onclick={() => download('pattern_places', { spec: $state.snapshot(spec) })}>{tr('Download the places (CSV)')}</button>
  </div>
  <div class="stack">{#each result.hits as f (f.feature_id)}<div class="place"><Quote hit={f} /><p class="muted">{f.title} · {featureName(f.method_id, f.category, f.value)} · {tr(BY[f.produced_by])} {#if f.passage_id}<button class="quiet" onclick={() => openPassage(f.doc_id, f.passage_id)}>{tr('Show')}</button>{/if}</p></div>{/each}</div>
  <Pager bind:page pages={Math.ceil(result.total / SIZE)} onchange={() => run(false)} />
{/if}

{#if saved.length}
  <section class="stack"><h2>{tr('Kept patterns')}</h2>
    {#each saved as q (q.pattern_id)}
      <div class="line"><span class="grow"><b>{q.name}</b> · {num(q.result_count ?? 0)}</span>
        <button class="quiet" onclick={() => { const s = q.spec; what = { method_id: s.method_id, category: s.category, value: s.value ?? '' }; near = s.near ? { ...s.near, value: s.near.value ?? '' } : null; group = s.group ?? 'document'; base = s.base ?? 'words'; decisions = s.decisions ?? ['accepted']; }}>{tr('Show')}</button>
        <button class="quiet" onclick={async () => { const r = await attempt(() => call('recount_pattern', { pattern_id: q.pattern_id })); if (r) { say(`${q.name}: ${num(r[0] ?? 0)} → ${num(r[1])}`); loadSaved(); } }}>{tr('Count again')}</button>
        <button class="quiet danger" onclick={async () => { await attempt(() => call('remove_pattern', { pattern_id: q.pattern_id })); loadSaved(); }}>{tr('Remove')}</button></div>
    {/each}</section>
{/if}

<style>
  .r { text-align: right; } .bar { width: 50%; } .bar div { display: inline-block; height: .85rem; background: var(--accent); border-radius: 2px; vertical-align: middle; min-width: 1px; } .bar span { padding-left: .5rem; }
  .place { border-bottom: 1px solid var(--rule); padding-bottom: .5rem; } .place .quiet { min-height: 0; padding-block: 0; }
</style>
