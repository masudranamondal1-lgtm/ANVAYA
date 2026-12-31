<script lang="ts">
  import { untrack } from 'svelte';
  import { call } from '../../lib/api';
  import { app, attempt, featureName, label, num, openPassage, say, scopeDocs, tr } from '../../lib/app.svelte';
  import { WHY } from '../../lib/labels';
  import type { Hit } from '../../lib/types';
  import Quote from '../../parts/Quote.svelte';

  const able = $derived(Object.values(app.methods).filter((m) => m.categories.some((c) => c.suggest)));
  let methodId = $state(sessionStorage.getItem('suggest.method') ?? 'grammar');
  const method = $derived(able.find((m) => m.id === methodId) ?? able[0]);
  let data = $state<{ counts: { category: string; value: string; n: number }[]; category: string; value: string; items: Hit[]; accuracy: any[] } | null>(null);
  let running = $state<{ at: number; of: number } | null>(null);
  let stop = false;
  let turn = 0;

  async function load(category = data?.category, value = data?.value) {
    const mine = ++turn;
    const r = await attempt(() => call('suggestions', { method_id: method.id, doc_ids: scopeDocs(), category, value }));
    if (mine === turn && r) data = r;
  }
  $effect(() => { method.id; app.scope; sessionStorage.setItem('suggest.method', method.id); untrack(() => { data = null; load(); }); });

  async function run() {
    const docs = scopeDocs();
    let found = 0;
    stop = false;
    for (let i = 0; i < docs.length && !stop; i++) {           // one text at a time, so stopping keeps what is done
      running = { at: i, of: docs.length };
      const n = await attempt(() => call<number>('run_rules', { method_id: method.id, doc_id: docs[i] }));
      if (n === undefined) break;
      found += n;
    }
    running = null;
    say(tr('{count} new suggestions.', { count: found }));
    load();
  }
  async function clear() { const n = await attempt(() => call<number>('clear_rules', { method_id: method.id, doc_ids: scopeDocs() })); if (n !== undefined) { say(tr('{count} removed.', { count: n })); load(); } }
  async function decide(ids: number[], decision: string) {
    if (await attempt(() => call('decide', { ids, decision })) === undefined) return;
    if (ids.length > 1) say(tr('{count} decided.', { count: ids.length }), { undo: async () => { await call('decide', { ids, decision: 'open' }); await load(); } });
    await load();
  }
  // R and W decide the first in the list
  function key(e: KeyboardEvent) {
    if (e.ctrlKey || e.metaKey || e.altKey || /INPUT|SELECT|TEXTAREA/.test((e.target as HTMLElement).tagName) || !data?.items.length) return;
    if (e.key.toLowerCase() === 'r') decide([data.items[0].feature_id], 'accepted');
    if (e.key.toLowerCase() === 'w') decide([data.items[0].feature_id], 'rejected');
  }
</script>

<svelte:window onkeydown={key} />
<div class="row">
  <label class="field" style="max-width: 18rem"><span>{tr('Method')}</span><select value={method.id} onchange={(e) => (methodId = e.currentTarget.value)}>{#each able as m (m.id)}<option value={m.id}>{label(m.name)}</option>{/each}</select></label>
  {#if running}<button onclick={() => (stop = true)}>{tr('Stop')}</button><span class="muted" role="status">{tr('Text {at} of {of}', { at: running.at + 1, of: running.of })}</span>
  {:else}<button class="main" onclick={run} disabled={!app.documents.length}>{tr('Run the rules')}</button><button onclick={clear}>{tr('Clear what is undecided')}</button>{/if}
</div>
<p class="muted">{tr('Rules propose, you decide. Verb forms and sentence types are read from endings and joining words, so expect mistakes.')}</p>

{#if data?.counts.length}
  <div class="two">
    <ul>{#each data.counts as c (c.category + c.value)}<li><button class="quiet" class:on={c.category === data.category && c.value === data.value} onclick={() => load(c.category, c.value)}><span>{featureName(method.id, c.category, c.value)}</span><span class="muted">{num(c.n)}</span></button></li>{/each}</ul>
    <div class="stack">
      {#each data.items as f (f.feature_id)}
        <div class="item">
          <div class="grow"><Quote hit={f} /><p class="muted">{f.title} · {tr(WHY[f.reason ?? ''] ?? f.reason ?? '')} <button class="quiet" onclick={() => openPassage(f.doc_id, f.passage_id)}>{tr('Show')}</button></p></div>
          <button onclick={() => decide([f.feature_id], 'accepted')}>{tr('Right')}</button><button onclick={() => decide([f.feature_id], 'rejected')}>{tr('Wrong')}</button>
        </div>
      {/each}
      <div class="line"><button onclick={() => decide(data!.items.map((f) => f.feature_id), 'accepted')}>{tr('All {count} here are right', { count: data.items.length })}</button><button onclick={() => decide(data!.items.map((f) => f.feature_id), 'rejected')}>{tr('All {count} here are wrong', { count: data.items.length })}</button>
        <span class="muted">{tr('Keys: R for right, W for wrong')}</span></div>
    </div>
  </div>
{:else if data && !running}<p class="note">{tr('No suggestions are waiting for this method.')}</p>{/if}

{#if data?.accuracy.length}
  <details><summary>{tr('How often the rules were right')}</summary>
    <table><thead><tr><th>{tr('What to mark')}</th><th>{tr('Checked')}</th><th>{tr('Right')}</th><th>{tr('Likely range')}</th></tr></thead>
      <tbody>{#each data.accuracy as r (r.category + r.rule)}<tr><td>{label(method.categories.find((c) => c.key === r.category)?.name) || r.category}</td><td>{num(r.checked)}</td><td>{num(Math.round(r.share * 100))}%</td><td>{num(Math.round(r.low * 100))}–{num(Math.round(r.high * 100))}%</td></tr>{/each}</tbody></table>
    <p class="muted">{tr('The range holds only if what you checked is a fair sample, not just the doubtful cases.')}</p></details>
{/if}

<style>
  .two { display: grid; grid-template-columns: 17rem minmax(0, 1fr); gap: 1.5rem; align-items: start; }
  ul { list-style: none; margin: 0; padding: 0; position: sticky; top: .5rem; max-height: 75vh; overflow: auto; }
  li button { width: 100%; justify-content: space-between; text-align: left; color: var(--text); } .on { background: var(--accent-soft); color: var(--accent-text); }
  .item { display: flex; gap: .5rem; align-items: center; border-bottom: 1px solid var(--rule); padding-bottom: .6rem; } .item .quiet { min-height: 0; padding-block: 0; }
</style>
