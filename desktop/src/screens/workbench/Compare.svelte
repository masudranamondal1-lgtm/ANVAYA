<script lang="ts">
  import { call, download } from '../../lib/api';
  import { app, attempt, num, openPassage, tr } from '../../lib/app.svelte';
  import { CHANGES } from '../../lib/labels';
  import Pager from '../../parts/Pager.svelte';
  const SIZE = 20;
  let first = $state(app.documents[0]?.doc_id ?? '');
  let second = $state(app.documents[1]?.doc_id ?? '');
  let kind = $state('editions');
  let only = $state(true);
  let page = $state(1);
  let r = $state<any>(null);
  let busy = $state(false);
  async function run(start = true) {
    if (start) page = 1;
    busy = true;
    r = (await attempt(() => call('compare', { first, second, kind, only_changes: only, offset: (page - 1) * SIZE, limit: SIZE }))) ?? null;
    busy = false;
  }
</script>

{#snippet words(changes: [string, string, string][], side: 1 | 2)}{#each changes as c, i (i)}{#if c[side]}<span class={c[0]}>{c[side]}</span>{' '}{/if}{/each}{/snippet}

{#if app.documents.length < 2}<p class="note">{tr('Import both versions as separate texts first.')}</p>
{:else}
  <div class="row">
    <label class="field"><span>{tr('First version')}</span><select bind:value={first}>{#each app.documents as d (d.doc_id)}<option value={d.doc_id}>{d.label}</option>{/each}</select></label>
    <label class="field"><span>{tr('Second version')}</span><select bind:value={second}>{#each app.documents as d (d.doc_id)}<option value={d.doc_id}>{d.label}</option>{/each}</select></label>
    <label class="field"><span>{tr('These are')}</span><select bind:value={kind} onchange={() => (r = null)}><option value="editions">{tr('Two editions')}</option><option value="translation">{tr('A text and its translation')}</option></select></label>
    <button class="main" onclick={() => run()} disabled={busy || first === second}>{busy ? tr('Comparing…') : tr('Compare')}</button>
  </div>
  {#if r}
    {#if kind === 'editions'}
      <div class="line"><span class="grow">{Object.entries(r.counts).filter(([, n]) => n).map(([k, n]) => `${tr(CHANGES[k])}: ${num(n as number)}`).join(' · ')}</span>
        <label class="check"><input type="checkbox" bind:checked={only} onchange={() => run()} />{tr('Only what differs')}</label><button onclick={() => download('comparison', { first, second, kind })}>{tr('Download the comparison (CSV)')}</button></div>
      <p class="muted"><span class="added">{tr('added')}</span> <span class="removed">{tr('removed')}</span> <span class="reworded">{tr('reworded')}</span> <span class="spelling">{tr('spelling')}</span></p>
    {:else}<p class="muted">{tr('Passages are paired by section and order, not by meaning. A different number of sentences shows where to look.')}</p>{/if}
    <div class="grid">
      {#each r.rows as x, i (i)}
        {#each [[x.a, 1, first], [x.b, 2, second]] as [p, side, doc] (side)}
          <div class="card" class:none={!p}>
            {#if p}<p class="bn" lang="bn">{#if x.changes.length}{@render words(x.changes, side)}{:else}{p.text}{/if}</p>
              <p class="muted"><button class="quiet" onclick={() => openPassage(doc, p.id)}>{tr('Show')}</button>{x.sentences ? tr('{count} sentences', { count: x.sentences[side - 1] }) : tr(CHANGES[x.kind])}</p>{/if}
          </div>
        {/each}
      {:else}<p class="note good">{tr('The two are the same.')}</p>{/each}
    </div>
    <Pager bind:page pages={Math.ceil(r.total / SIZE)} onchange={() => run(false)} />
  {/if}
{/if}

<style>
  .grid { display: grid; grid-template-columns: 1fr 1fr; gap: .6rem; } .none { background: none; border-style: dashed; } .quiet { min-height: 0; padding: 0 .5rem 0 0; }
  .added { background: var(--accent-soft); } .removed { background: var(--danger-soft); } .reworded { background: var(--warning-soft); } .spelling { background: var(--info-soft); }
  .added, .removed, .reworded, .spelling { border-radius: 2px; padding: 0 .15em; }
</style>
