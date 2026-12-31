<script lang="ts">
  import { untrack } from 'svelte';
  import { call } from '../../lib/api';
  import { app, attempt, tr } from '../../lib/app.svelte';
  import { EDIT_KINDS, LEVELS, SCOPES } from '../../lib/labels';
  import CategoryPicker from '../../parts/CategoryPicker.svelte';
  import EntityPicker from '../../parts/EntityPicker.svelte';
  import EvidenceForm from '../../parts/EvidenceForm.svelte';
  import MarkForm from '../../parts/MarkForm.svelte';
  import Tabs from '../../parts/Tabs.svelte';

  type Part = { text: string; start: number; end: number; match: string | null };
  type Tab = 'entity' | 'analyse' | 'correct' | 'comment';
  let { chosen, onchanged }: { chosen: { passage_id: string; start: number; end: number; text: string }; onchanged: (message?: string, undo?: () => unknown) => unknown } = $props();
  const spot = untrack(() => ({ doc_id: app.doc, ...chosen }));   // the parent makes a new one for each selection
  let tab = $state<Tab>((sessionStorage.getItem('reader.tab') as Tab) ?? 'entity');
  $effect(() => sessionStorage.setItem('reader.tab', tab));

  // entity
  let info = $state<{ parts: Part[]; one_word: boolean; passage: string } | null>(null);
  let part = $state(0);
  let isNew = $state(false);
  let entity = $state<string | null>(null);
  let name = $state('');
  let category = $state<{ id?: number; name?: string }>(JSON.parse(sessionStorage.getItem('reader.category') ?? '{}'));
  let note = $state('');
  let others = $state<{ passage_id: string; start: number; context: string; use: boolean }[]>([]);
  let level = $state('phrase');
  let busy = $state(false);
  const piece = $derived(info?.parts[part]);
  const place = $derived({ doc_id: spot.doc_id, passage_id: spot.passage_id, start: level === 'paragraph' ? null : spot.start, end: level === 'paragraph' ? null : spot.end, level });

  $effect(() => {
    attempt(() => call('selection', { ...spot })).then((r) => {
      if (!r) return;
      info = r;
      level = r.one_word ? 'word' : 'phrase';
      const known = r.parts.findIndex((p: Part) => p.match);
      take(known >= 0 ? known : 0);
    });
  });
  function take(i: number) {
    part = i;
    const p = info!.parts[i];
    entity = p.match; isNew = !p.match; name = p.text;
    others = [];
    call('same_name', { doc_id: spot.doc_id, text: p.text, passage_id: spot.passage_id, start: p.start }).then((h) => { if (part === i) others = h.map((x: any) => ({ ...x, use: true })); }, () => {});
  }
  async function annotate() {
    busy = true;
    const also = others.filter((o) => o.use).map(({ use, ...o }) => o);
    const r = await attempt(() => call('annotate', { doc_id: spot.doc_id, passage_id: spot.passage_id, start: piece!.start, end: piece!.end, note, also, ...(isNew ? { name, category } : { entity_id: entity }) }));
    busy = false;
    if (!r) return;
    if (isNew && category.id) sessionStorage.setItem('reader.category', JSON.stringify(category));
    onchanged(r.more ? tr('Marked here and in {count} other places.', { count: r.more }) : tr('Marked.'));
  }

  // correction
  let fresh = $state(spot.text);
  let kind = $state('ocr');
  let reason = $state('');
  let scope = $state('here');
  let found = $state<{ total: number; examples: string[] } | null>(null);
  let whole = $state<string | null>(null);
  $effect(() => { if (scope !== 'here') { found = null; attempt(() => call('find_for_correction', { doc_id: spot.doc_id, text: chosen.text, scope })).then((r) => (found = r ?? null)); } });
  async function correct() {
    busy = true;
    const r = await attempt(async () => whole !== null
      ? (await call('edit_paragraph', { passage_id: spot.passage_id, old: info!.passage, new: whole, kind, reason }), { done: 1, problems: [] as string[] })
      : call('correct', { ...spot, new: fresh, kind, reason, scope, expected: found?.total ?? null }));
    busy = false;
    if (!r) return;
    onchanged([tr('{count} correction(s) made.', { count: r.done }), ...r.problems].join(' '));
  }

  // comment
  let body = $state('');
  async function comment() { if (await attempt(() => call('comment', { passage_id: spot.passage_id, start: spot.start, end: spot.end, text: chosen.text, body })) !== undefined) onchanged(tr('Comment saved.')); }
</script>

<p class="bn words" lang="bn"><mark>{chosen.text.length > 160 ? chosen.text.slice(0, 160) + '…' : chosen.text}</mark></p>
<Tabs bind:active={tab} tabs={[['entity', tr('Entity')], ['analyse', tr('Analyse')], ['correct', tr('Correct')], ['comment', tr('Comment')]]} />

{#if tab === 'entity' && info && piece}
  {#if info.parts.length > 1}
    <fieldset><legend>{tr('Which part')}</legend>{#each info.parts.slice(0, 6) as p, i (p.text)}<label class="check bn"><input type="radio" checked={part === i} onchange={() => take(i)} />{p.text}</label>{/each}</fieldset>
  {/if}
  <div class="line"><label class="check"><input type="radio" checked={!isNew} onchange={() => (isNew = false)} disabled={!app.entities.length} />{tr('Existing entity')}</label><label class="check"><input type="radio" checked={isNew} onchange={() => (isNew = true)} />{tr('New entity')}</label></div>
  {#if isNew}
    <label class="field"><span>{tr('Name')}</span><input bind:value={name} /></label>
    <CategoryPicker bind:value={category} />
  {:else}<EntityPicker bind:value={entity} />{/if}
  <label class="field"><span>{tr('Note (optional)')}</span><input bind:value={note} /></label>
  {#if others.length}
    {@const n = others.filter((o) => o.use).length}
    <label class="check"><input type="checkbox" checked={n > 0} indeterminate={n > 0 && n < others.length} onchange={(e) => others.forEach((o) => (o.use = e.currentTarget.checked))} />{tr('Also mark the same name in {count} other place(s)', { count: others.length })}</label>
    <details><summary>{tr('Look at them')}</summary><div class="list">{#each others as o (`${o.passage_id}:${o.start}`)}<label class="check bn"><input type="checkbox" bind:checked={o.use} /><span>{o.context}</span></label>{/each}</div></details>
  {/if}
  <div><button class="main" onclick={annotate} disabled={busy || (isNew ? !name.trim() || !(category.id || category.name?.trim()) : !entity)}>{tr('Mark')}</button></div>
{:else if tab === 'analyse' && info}
  <label class="field"><span>{tr('The selection is a')}</span><select bind:value={level}>{#each ['word', 'phrase', 'clause', 'sentence', 'line', 'paragraph'] as l (l)}<option value={l}>{tr(LEVELS[l])}</option>{/each}</select></label>
  <MarkForm {place} onsaved={(id) => onchanged(tr('Mark saved.'), () => call('remove_mark', { feature_id: id }))} />
  <details><summary>{tr('Use as evidence for a claim')}</summary><EvidenceForm {place} /></details>
{:else if tab === 'correct' && info}
  {#if whole === null}
    <label class="field"><span>{tr('Replace with')}</span><input class="bn" bind:value={fresh} /></label>
    <fieldset><legend>{tr('Where')}</legend>{#each Object.entries(SCOPES) as [k, v] (k)}<label class="check"><input type="radio" bind:group={scope} value={k} />{tr(v)}</label>{/each}</fieldset>
    {#if scope !== 'here' && found}<details><summary>{tr('{count} occurrence(s) of the word will change.', { count: found.total })}</summary><div class="list bn">{#each found.examples as x, i (i)}<p>{x}</p>{/each}</div></details>{/if}
    <div><button class="quiet" onclick={() => (whole = info!.passage)}>{tr('Edit the whole paragraph')}</button></div>
  {:else}
    <label class="field"><span>{tr('Paragraph')}</span><textarea class="bn" rows="10" bind:value={whole}></textarea></label>
    <div><button class="quiet" onclick={() => (whole = null)}>{tr('Back to the selected words')}</button></div>
  {/if}
  <label class="field"><span>{tr('Kind of change')}</span><select bind:value={kind}>{#each Object.entries(EDIT_KINDS) as [k, v] (k)}<option value={k}>{tr(v)}</option>{/each}</select></label>
  <label class="field"><span>{tr('Reason and evidence (required)')}</span><textarea bind:value={reason}></textarea></label>
  <div><button class="main" onclick={correct} disabled={busy || !reason.trim() || (whole !== null ? whole === info.passage : fresh === chosen.text || (scope !== 'here' && !found?.total))}>{tr('Apply correction')}</button></div>
{:else if tab === 'comment'}
  <label class="field"><span>{tr('Comment')}</span><textarea rows="5" bind:value={body}></textarea></label>
  <div><button class="main" onclick={comment} disabled={!body.trim()}>{tr('Save comment')}</button></div>
{/if}

<style>
  .words { padding-right: 2rem; }
  fieldset { border: 0; padding: 0; margin: 0; display: flex; flex-direction: column; gap: .15rem; } legend { font-size: .85rem; color: var(--muted); padding: 0; }
  .list { max-height: 14rem; overflow: auto; display: flex; flex-direction: column; gap: .3rem; padding-top: .4rem; font-size: .95rem; } .list .check { align-items: baseline; }
</style>
