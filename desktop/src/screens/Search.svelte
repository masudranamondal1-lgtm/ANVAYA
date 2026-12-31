<script lang="ts">
  import { onMount } from 'svelte';
  import { call, download } from '../lib/api';
  import { app, attempt, openPassage, scopeDocs, tr } from '../lib/app.svelte';
  import { MODES } from '../lib/labels';
  import Pager from '../parts/Pager.svelte';
  import Quote from '../parts/Quote.svelte';
  import Scope from '../parts/Scope.svelte';

  const SIZE = 25;
  const kept = JSON.parse(sessionStorage.getItem('search') ?? '{}');
  let query = $state<string>(app.params.query ?? kept.query ?? '');
  let mode = $state<string>(kept.mode ?? 'start');
  let page = $state<number>(kept.page ?? 1);
  let asked = $state('');
  let result = $state<any>(null);
  let box: HTMLInputElement;
  let turn = 0;

  async function run(first = true) {
    if (first) page = 1;
    sessionStorage.setItem('search', JSON.stringify({ query, mode, page }));
    if (!query.trim()) { result = null; return; }
    const mine = ++turn;
    const q = query;
    const r = await attempt(() => call('search', { query: q, mode, doc_ids: scopeDocs(), offset: (page - 1) * SIZE, limit: SIZE }));
    if (mine === turn && r) { result = r; asked = q; }
  }
  onMount(() => { box.focus(); if (query) run(false); });
</script>

<div class="screen">
  <h1>{tr('Search')}</h1>
  <form class="row" onsubmit={(e) => { e.preventDefault(); run(); }}>
    <label class="field" style="flex: 3 1 16rem"><span>{tr('Word or phrase')}</span><input type="search" bind:this={box} bind:value={query} /></label>
    <label class="field"><span>{tr('Match')}</span><select bind:value={mode} onchange={() => run()}>{#each Object.entries(MODES) as [k, v] (k)}<option value={k}>{tr(v)}</option>{/each}</select></label>
    <Scope onchange={() => run()} />
    <button class="main">{tr('Search')}</button>
  </form>
  {#if result && !result.total}<p class="note">{tr('Nothing was found in these texts.')}</p>
  {:else if result}
    <div class="line"><b class="grow">{tr('{total} places in {passages} passages of {texts} texts', { total: result.total, passages: result.passages, texts: result.documents.length })}</b>
      <button onclick={() => download('search_results', { query: asked, mode, doc_ids: scopeDocs() })}>{tr('Download all places (CSV)')}</button></div>
    {#if result.documents.length > 1}
      <details><summary>{tr('How often in each text')}</summary><table><tbody>{#each result.documents as [id, title, n] (id)}<tr><td>{title}</td><td>{tr('{count} places', { count: n })}</td></tr>{/each}</tbody></table></details>
    {/if}
    <ol>
      {#each result.hits as h, i (`${h.passage_id}-${h.start}-${i}`)}
        <li><button onclick={() => openPassage(h.doc_id, h.passage_id)}><Quote hit={h} /><span class="muted">{h.title}{h.heading ? ` · ${h.heading}` : ''}</span></button></li>
      {/each}
    </ol>
    <Pager bind:page pages={Math.ceil(result.total / SIZE)} onchange={() => run(false)} />
  {/if}
</div>

<style>
  ol { list-style: none; padding: 0; margin: 0; border-top: 1px solid var(--rule); }
  li button { width: 100%; display: block; text-align: left; border: 0; border-bottom: 1px solid var(--rule); border-radius: 0; background: none; padding: .5rem .3rem; }
  li button:hover { background: var(--card); }
  li .muted { display: block; }
</style>
