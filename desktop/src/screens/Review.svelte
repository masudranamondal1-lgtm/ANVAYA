<script lang="ts">
  import { untrack } from 'svelte';
  import { call } from '../lib/api';
  import { app, attempt, categoryName, go, loadEntities, loadLibrary, num, openPassage, say, tr } from '../lib/app.svelte';
  import Quote from '../parts/Quote.svelte';

  type Row = { word: string; times: number; confidence: number; category_id: number | null; match: string | null; match_name: string | null; text: string; parts: string[]; example: any; action: '' | 'accept' | 'reject' | 'never'; link: boolean; name: string; more?: any[] };
  const SIZE = 60;
  let rows = $state<Row[]>([]);
  let extra = $state<{ hidden: number; rejected: { word: string; times: number }[]; never: string[] } | null>(null);
  let least = $state(0.7);
  let shown = $state(SIZE);
  let filter = $state('');
  let progress = $state<[number, number] | null>(null);
  let turn = 0;

  async function load() {
    if (!app.doc) return;
    const mine = ++turn;
    const r = await attempt(() => call('names_waiting', { doc_id: app.doc, min_confidence: least }));
    if (mine !== turn || !r) return;
    const before = new Map(rows.filter((x) => x.action).map((x) => [x.word, x]));
    rows = r.words.map((w: any) => before.get(w.word) ?? { ...w, action: '', link: !!w.match, name: w.text });
    extra = r;
  }
  $effect(() => { app.doc; app.visit; untrack(() => { rows = []; extra = null; shown = SIZE; load(); }); });
  const seen = $derived(rows.filter((r) => !filter.trim() || r.word.normalize('NFC').includes(filter.trim().normalize('NFC'))));
  const chosen = $derived(rows.filter((r) => r.action));

  async function find() {
    const doc = app.doc;
    progress = [0, 1];
    const timer = setInterval(() => call('recognition_progress', { doc_id: doc }).then((p) => p && progress && (progress = p), () => {}), 400);
    const n = await attempt(() => call<number>('find_names', { doc_id: doc }));
    clearInterval(timer);
    progress = null;
    if (n !== undefined && doc === app.doc) { rows = []; say(tr('{count} places found.', { count: n })); load(); }
  }
  async function apply() {
    const decisions = chosen.map((r) => ({ word: r.word, action: r.action, text: r.text, ...(r.link && r.match ? { entity_id: r.match } : { name: r.name, category_id: r.category_id }) }));
    const d = await attempt(() => call('decide_names', { doc_id: app.doc, decisions }));
    if (!d) return;
    say(tr('{linked} places marked, {created} new entities, {rejected} refused.', d) + (d.left ? ' ' + tr('{count} places did not fit the shortened word and still wait.', { count: d.left }) : ''));
    rows = rows.filter((r) => !r.action);
    await Promise.all([load(), loadEntities(), loadLibrary()]);
  }
  const all = (action: Row['action']) => seen.slice(0, shown).forEach((r) => (r.action = action));
  async function examples(r: Row) { r.more = r.more ? undefined : ((await attempt(() => call('name_examples', { doc_id: app.doc, word: r.word }))) ?? []); }
  const incomplete = $derived(chosen.some((r) => r.action === 'accept' && !(r.link && r.match) && (!r.name.trim() || !r.category_id)));
</script>

<div class="screen">
  <h1>{tr('Names to review')}</h1>
  {#if !app.documents.length}<p>{tr('There are no texts yet.')} <button class="quiet" onclick={() => go('library')}>{tr('Import a text')}</button></p>
  {:else}
    <div class="row">
      <label class="field"><span>{tr('Text')}</span><select bind:value={app.doc}>{#each app.documents as d (d.doc_id)}<option value={d.doc_id}>{d.label}</option>{/each}</select></label>
      <label class="field" style="max-width: 15rem"><span>{tr('Show')}</span><select bind:value={least} onchange={load}><option value={0.85}>{tr('Only the surest')}</option><option value={0.7}>{tr('The likely ones')}</option><option value={0}>{tr('Everything')}</option></select></label>
      <button class={rows.length ? '' : 'main'} onclick={find} disabled={!!progress}>{progress ? tr('Looking…') : rows.length ? tr('Look again') : tr('Find names in this text')}</button>
    </div>
    {#if progress}<progress max={progress[1]} value={progress[0]} aria-label={tr('Looking…')}></progress>{/if}
    <p class="muted">{tr('Built-in rules and your word lists look for names. Nothing leaves this computer. Looking again replaces what still waits, not what you decided.')}
      <button class="quiet" onclick={() => go('old:page_ai_review')}>{tr('Ask Wikidata (earlier screen)')}</button></p>

    {#if rows.length}
      <div class="line bar"><input type="search" placeholder={tr('Find a word')} aria-label={tr('Find a word')} bind:value={filter} style="width: 12rem" />
        <span class="muted grow">{tr('{count} words wait', { count: rows.length })}{extra?.hidden ? ` · ${tr('{count} less likely ones are hidden', { count: extra.hidden })}` : ''}</span>
        <button class="quiet" onclick={() => all('accept')}>{tr('Mark all')}</button><button class="quiet" onclick={() => all('reject')}>{tr('Refuse all')}</button><button class="quiet" onclick={() => all('')}>{tr('Clear')}</button>
        <button class="main" onclick={apply} disabled={!chosen.length || incomplete}>{tr('Apply {count} decision(s)', { count: chosen.length })}</button></div>
      <table>
        <thead><tr><th>{tr('Word')}</th><th>{tr('Decision')}</th><th>{tr('Entity')}</th><th>{tr('Example')}</th></tr></thead>
        <tbody>
          {#each seen.slice(0, shown) as r (r.word)}
            <tr class:done={r.action} class:no={r.action === 'reject' || r.action === 'never'}>
              <td><b class="bn">{r.word}</b><span class="muted" style="padding-left: .4rem">{num(r.times)}×</span></td>
              <td class="acts">
                {#each [['accept', tr('Mark')], ['reject', tr('Refuse')], ['never', tr('Never')]] as [k, v] (k)}<button aria-pressed={r.action === k} class:on={r.action === k} title={k === 'never' ? tr('Refuse, and never suggest this word again') : undefined} onclick={() => (r.action = r.action === k ? '' : (k as Row['action']))}>{v}</button>{/each}</td>
              <td class="ent">
                {#if r.parts.length > 1}<select aria-label={tr('Which part')} value={r.text} onchange={(e) => { if (r.name === r.text) r.name = e.currentTarget.value; r.text = e.currentTarget.value; }}>{#each r.parts as p (p)}<option>{p}</option>{/each}</select>{/if}
                {#if r.match}<label class="check"><input type="checkbox" bind:checked={r.link} />{tr('is {name}', { name: r.match_name ?? '' })}</label>{/if}
                {#if !r.match || !r.link}<input aria-label={tr('Name')} bind:value={r.name} /><select aria-label={tr('Category')} bind:value={r.category_id}>{#each app.categories as c (c.id)}<option value={c.id}>{categoryName(c.name)}</option>{/each}</select>{/if}
              </td>
              <td>{#if r.example}<Quote hit={r.example} small />{/if}{#if r.times > 1}<button class="quiet tiny" onclick={() => examples(r)}>{r.more ? tr('Fewer') : tr('More examples')}</button>{/if}
                {#if r.more}<ul>{#each r.more as x, i (i)}<li><Quote hit={x} small /> <button class="quiet tiny" onclick={() => openPassage(app.doc, x.passage_id)}>{tr('Show')}</button></li>{/each}</ul>{/if}</td>
            </tr>
          {/each}
        </tbody>
      </table>
      {#if seen.length > shown}<div><button onclick={() => (shown += SIZE)}>{tr('Show more')}</button></div>{/if}
    {:else if extra && !progress}<p class="note">{extra.hidden ? tr('{count} less likely ones are hidden', { count: extra.hidden }) : tr('No names are waiting in this text.')}</p>{/if}

    {#if extra?.rejected.length || extra?.never.length}
      <details><summary>{tr('Refused words')}</summary>
        <div class="line refused">{#each extra.rejected as x (x.word)}<button class="chip" title={tr('Put it back')} onclick={async () => { await attempt(() => call('restore_names', { doc_id: app.doc, word: x.word })); load(); }}>{x.word} · {num(x.times)} ↩</button>{/each}</div>
        {#if extra.never.length}<p class="muted">{tr('Never suggested again:')}</p><div class="line refused">{#each extra.never as x (x)}<button class="chip" title={tr('Allow it again')} onclick={async () => { await attempt(() => call('allow_word', { word: x })); load(); }}>{x} ↩</button>{/each}</div>{/if}
      </details>
    {/if}
  {/if}
</div>

<style>
  .bar { position: sticky; top: 0; background: var(--bg); padding: .5rem 0; z-index: 5; }
  .acts { white-space: nowrap; } .acts button { padding: .15rem .55rem; min-height: 1.8rem; } .acts .on { background: var(--accent); color: var(--on-accent); border-color: var(--accent); } .no .on { background: var(--danger); border-color: var(--danger); color: var(--bg); }
  .ent { width: 24%; } .ent input:not([type='checkbox']), .ent select { min-height: 1.8rem; padding: .15rem .4rem; margin-bottom: .2rem; } .no .ent { opacity: .45; }
  .tiny { min-height: 0; padding: 0 .3rem; font-size: .85rem; } ul { margin: .3rem 0 0; padding-left: 1rem; } progress { width: 100%; accent-color: var(--accent); }
  .refused { gap: .35rem; padding: .4rem 0; } .refused button { min-height: 0; }
</style>
