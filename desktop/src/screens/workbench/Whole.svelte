<script lang="ts">
  import { untrack } from 'svelte';
  import { call } from '../../lib/api';
  import { app, attempt, featureName, tr } from '../../lib/app.svelte';
  import { LEVELS } from '../../lib/labels';
  import MarkForm from '../../parts/MarkForm.svelte';
  import type { Hit } from '../../lib/types';
  let heads = $state<any[]>([]);
  let at = $state('');
  let marks = $state<Hit[]>([]);
  async function load() { if (app.doc) [heads, marks] = (await attempt(() => Promise.all([call('outline', { doc_id: app.doc }), call('text_marks', { doc_id: app.doc })]))) ?? [[], []]; }
  $effect(() => { app.doc; untrack(() => { at = ''; load(); }); });
  const place = $derived({ doc_id: app.doc, level: at ? 'section' : 'text', passage_id: at || null, start: null, end: null });
</script>

{#if app.documents.length}
  <div class="row">
    <label class="field"><span>{tr('Text')}</span><select bind:value={app.doc}>{#each app.documents as d (d.doc_id)}<option value={d.doc_id}>{d.label}</option>{/each}</select></label>
    <label class="field"><span>{tr('Mark')}</span><select bind:value={at}><option value="">{tr('Whole text')}</option>{#each heads as h (h.passage_id)}<option value={h.passage_id}>{'\u00a0\u00a0'.repeat(h.level - 1)}{h.text}</option>{/each}</select></label>
  </div>
  {#key place.doc_id + at}<MarkForm {place} onsaved={load} />{/key}
  {#each marks as f (f.feature_id)}
    <div class="line card"><span class="grow"><b>{featureName(f.method_id, f.category, f.value)}</b><br /><span class="muted">{tr(LEVELS[f.level])}{f.level === 'section' ? `: ${f.match}` : ''}{f.note ? ` · ${f.note}` : ''}</span></span>
      <button class="quiet danger" onclick={async () => { await attempt(() => call('remove_mark', { feature_id: f.feature_id })); load(); }}>{tr('Remove')}</button></div>
  {/each}
{/if}
