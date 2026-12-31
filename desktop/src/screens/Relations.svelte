<script lang="ts">
  import { onMount } from 'svelte';
  import { call, download } from '../lib/api';
  import { app, attempt, categoryName, docTitle, loadEntities, num, openPassage, say, tr } from '../lib/app.svelte';
  import { ASSESSMENTS, DOMAINS, VERIFICATION } from '../lib/labels';
  import EntityPicker from '../parts/EntityPicker.svelte';
  import Tabs from '../parts/Tabs.svelte';

  type Form = { relationship_id: string | null; source: string | null; target: string | null; type_id: number; description: string; doc_id: string; assessment: string; passage_id: string };
  let tab = $state<'list' | 'pairs'>('list');
  let list = $state<any[]>([]);
  let types = $state<any[]>([]);
  let form = $state<Form | null>(null);
  let shared = $state<any[]>([]);
  let ev = $state<{ evidence: any[]; passages: any[] } | null>(null);
  let more = $state({ text: '', domain: 'Historical', author: '', title: '', year: '', pages: '', url: '', note: '' });
  let query = $state('');
  let assessment = $state('');
  let typeName = $state<string | null>(null);
  let directed = $state(true);
  let pairs = $state<any[]>([]);
  let least = $state(2);
  let where = $state('');
  let pairType = $state<Record<string, { type: number; flip: boolean }>>({});

  async function load() { const r = await attempt(() => call('relationships')); if (r) { list = r.relationships; types = r.types; } }
  onMount(() => { load(); loadEntities().catch(() => {}); });
  const seen = $derived(list.filter((r) => (!query.trim() || `${r.source_name} ${r.type_name} ${r.target_name} ${r.description ?? ''}`.normalize('NFC').toLowerCase().includes(query.trim().normalize('NFC').toLowerCase())) && (!assessment || (r.research_assessment ?? 'unassessed') === assessment)));
  const loadPairs = async () => { const r = await attempt(() => call('pairs', { doc_id: where || null, at_least: least })); if (r) { const usual = (types.find((t) => t.name === 'connected_to') ?? types[0])?.type_id; for (const p of r) pairType[p.a + p.b] ??= { type: usual, flip: false }; pairs = r; } };
  $effect(() => { if (tab === 'pairs') { least; where; loadPairs(); } });
  $effect(() => { const s = form?.source, t = form?.target; shared = []; if (form && !form.relationship_id && s && t && s !== t) call('shared_passages', { a: s, b: t }).then((r) => { if (form?.source === s && form?.target === t) shared = r; }, () => {}); });

  const blank = (): Form => ({ relationship_id: null, source: null, target: null, type_id: types[0]?.type_id, description: '', doc_id: '', assessment: 'unassessed', passage_id: '' });
  async function open(r: any) {
    form = { relationship_id: r.relationship_id, source: r.source_entity_id, target: r.target_entity_id, type_id: types.find((t) => t.name === r.type_name)?.type_id, description: r.description ?? '', doc_id: r.doc_id ?? '', assessment: r.research_assessment ?? 'unassessed', passage_id: '' };
    ev = null;
    loadEvidence();
  }
  const loadEvidence = async () => { ev = (await attempt(() => call('relationship_evidence', { relationship_id: form!.relationship_id }))) ?? null; };
  async function save() {
    const f = form!;
    if (typeName !== null) { const t = await attempt(() => call('add_relationship_type', { name: typeName, directed })); if (t === undefined) return; f.type_id = t; typeName = null; await load(); }
    const { relationship_id, passage_id, ...rest } = f;
    const args = { ...rest, doc_id: f.doc_id || null };
    const ok = await attempt(() => relationship_id ? call('save_relationship', { ...args, relationship_id }) : call('add_relationship', { ...args, passage_id: passage_id || null }));
    if (ok === undefined) return;
    form = null; say(tr('Relationship saved.')); load();
  }
  async function trash() {
    const id = form!.relationship_id!;
    if (await attempt(() => call('trash_relationship', { relationship_id: id })) === undefined) return;
    form = null; load();
    say(tr('The relationship was moved to Trash.'), { undo: async () => { await call('trash_relationship', { relationship_id: id, restore: true }); await load(); } });
  }
  async function evidence(name: string, args: object) { if (await attempt(() => call(name, args)) !== undefined) { await loadEvidence(); load(); return true; } }
  async function make(p: any) {
    const c = pairType[p.a + p.b];
    const [source, target] = c.flip ? [p.b, p.a] : [p.a, p.b];
    if (await attempt(() => call('add_relationship', { source, target, type_id: c.type, doc_id: where || null, assessment: 'tentative', passage_id: p.sample })) !== undefined) { pairs = pairs.filter((x) => x !== p); load(); }
  }
</script>

{#snippet typeOptions()}{#each [...new Set(types.map((t) => t.group_name ?? 'General'))] as g (g)}<optgroup label={g}>{#each types.filter((t) => (t.group_name ?? 'General') === g) as t (t.type_id)}<option value={t.type_id}>{t.name.replaceAll('_', ' ')}{t.directed ? '' : ' ↔'}</option>{/each}</optgroup>{/each}{/snippet}

<div class="screen">
  <div class="line"><h1 class="grow">{tr('Relationships')}</h1>{#if !form}<button class="main" disabled={app.entities.length < 2} onclick={() => { form = blank(); typeName = null; }}>{tr('New relationship')}</button>{/if}</div>
  {#if app.entities.length < 2}<p class="note">{tr('A relationship joins two entities. Mark some names in the Reader first.')}</p>{/if}

  {#if form}
    <div class="card stack">
      <div class="row"><EntityPicker bind:value={form.source} name={tr('From')} exclude={form.target} />
        {#if typeName === null}<label class="field"><span>{tr('Type')}</span><select value={form.type_id} onchange={(e) => { if (e.currentTarget.value === 'new') typeName = ''; else form!.type_id = +e.currentTarget.value; }}>{@render typeOptions()}<option value="new">{tr('+ New type')}</option></select></label>
        {:else}<label class="field"><span>{tr('Name of the new type')}</span><input bind:value={typeName} /></label><label class="check"><input type="checkbox" bind:checked={directed} />{tr('Has a direction')}</label>{/if}
        <EntityPicker bind:value={form.target} name={tr('To')} exclude={form.source} />
        <button onclick={() => ([form!.source, form!.target] = [form!.target, form!.source])} title={tr('Turn round')} aria-label={tr('Turn round')}>⇄</button></div>
      <label class="field"><span>{tr('Description / interpretation')}</span><textarea bind:value={form.description}></textarea></label>
      <div class="row"><label class="field"><span>{tr('Assessment')}</span><select bind:value={form.assessment}>{#each Object.entries(ASSESSMENTS) as [k, v] (k)}<option value={k}>{tr(v)}</option>{/each}</select></label>
        <label class="field"><span>{tr('Text')}</span><select bind:value={form.doc_id}><option value="">{tr('Not tied to one text')}</option>{#each app.documents as d (d.doc_id)}<option value={d.doc_id}>{d.label}</option>{/each}</select></label></div>
      {#if !form.relationship_id && shared.length}<label class="field"><span>{tr('Evidence: {count} passage(s) mention both', { count: shared.length })}</span><select bind:value={form.passage_id}><option value="">—</option>{#each shared as p (p.passage_id)}<option value={p.passage_id}>{docTitle(p.doc_id)} · {p.plain_text.slice(0, 120)}</option>{/each}</select></label>{/if}
      <div class="line"><button class="main" onclick={save} disabled={!form.source || !form.target || (typeName !== null && !typeName.trim())}>{tr('Save')}</button><button onclick={() => (form = null)}>{tr('Close')}</button>{#if form.relationship_id}<span class="grow"></span><button class="danger" onclick={trash}>{tr('Move to Trash')}</button>{/if}</div>

      {#if form.relationship_id && ev}
        <h2>{tr('Evidence')}</h2>
        {#each ev.evidence as e (e.evidence_id)}
          <div class="ev stack"><p class="bn">{e.source_text}</p>{#if e.author || e.source_title}<p class="muted">{[e.author, e.source_title, e.publication_year, e.page_reference, e.url].filter(Boolean).join(' · ')}</p>{/if}{#if e.researcher_note}<p>{e.researcher_note}</p>{/if}
            <div class="line"><span class="chip">{tr(DOMAINS[e.evidence_domain] ?? 'Literary')}</span><select aria-label={tr('Verification')} value={e.verification_status ?? 'unverified'} style="width: auto" onchange={(x) => evidence('verify_evidence', { evidence_id: e.evidence_id, status: x.currentTarget.value })}>{#each Object.entries(VERIFICATION) as [k, v] (k)}<option value={k}>{tr(v)}</option>{/each}</select>
              {#if e.source_type === 'passage'}<button class="quiet" onclick={() => openPassage(e.source_identifier.split('-P')[0], e.source_identifier)}>{tr('Show')}</button>{/if}<button class="quiet danger" onclick={() => evidence('remove_relationship_evidence', { evidence_id: e.evidence_id })}>{tr('Remove')}</button></div></div>
        {:else}<p class="muted">{tr('None yet')}</p>{/each}
        {#if ev.passages.length}<label class="field"><span>{tr('Attach a passage that mentions both')}</span><select value="" onchange={(e) => evidence('add_relationship_evidence', { relationship_id: form!.relationship_id, passage_id: e.currentTarget.value })}><option value="" disabled>{tr('Choose')}</option>{#each ev.passages as p (p.passage_id)}<option value={p.passage_id}>{docTitle(p.doc_id)} · {p.plain_text.slice(0, 120)}</option>{/each}</select></label>{/if}
        <details><summary>{tr('Add evidence from outside the texts')}</summary><div class="stack" style="padding-top: .6rem">
          <label class="field"><span>{tr('Evidence text')}</span><textarea bind:value={more.text}></textarea></label>
          <div class="row"><label class="field"><span>{tr('Domain')}</span><select bind:value={more.domain}>{#each Object.entries(DOMAINS) as [k, v] (k)}<option value={k}>{tr(v)}</option>{/each}</select></label><label class="field"><span>{tr('Author')}</span><input bind:value={more.author} /></label><label class="field"><span>{tr('Title')}</span><input bind:value={more.title} /></label></div>
          <div class="row"><label class="field"><span>{tr('Year')}</span><input bind:value={more.year} /></label><label class="field"><span>{tr('Pages')}</span><input bind:value={more.pages} /></label><label class="field"><span>{tr('Web address')}</span><input bind:value={more.url} /></label></div>
          <label class="field"><span>{tr('Note (optional)')}</span><input bind:value={more.note} /></label>
          <div><button disabled={!more.text.trim()} onclick={async () => { if (await evidence('add_relationship_evidence', { relationship_id: form!.relationship_id, ...more })) more = { ...more, text: '', author: '', title: '', year: '', pages: '', url: '', note: '' }; }}>{tr('Attach evidence')}</button></div></div></details>
      {/if}
    </div>
  {:else}
    <Tabs bind:active={tab} tabs={[['list', tr('All relationships')], ['pairs', tr('Named together')]]} />
    {#if tab === 'list'}
      {#if list.length}
        <div class="row"><label class="field"><span>{tr('Search')}</span><input type="search" bind:value={query} /></label><label class="field" style="max-width: 13rem"><span>{tr('Assessment')}</span><select bind:value={assessment}><option value="">{tr('Any')}</option>{#each Object.entries(ASSESSMENTS) as [k, v] (k)}<option value={k}>{tr(v)}</option>{/each}</select></label><button onclick={() => download('relationship_table')}>{tr('Download (CSV)')}</button></div>
        <table><thead><tr><th>{tr('From')}</th><th>{tr('Type')}</th><th>{tr('To')}</th><th>{tr('Assessment')}</th><th>{tr('Evidence')}</th><th></th></tr></thead>
          <tbody>{#each seen.slice(0, 500) as r (r.relationship_id)}<tr><td><b>{r.source_name}</b></td><td>{r.directed ? '→' : '↔'} {r.type_name.replaceAll('_', ' ')}{#if r.description}<p class="muted">{r.description}</p>{/if}</td><td><b>{r.target_name}</b></td><td>{tr(ASSESSMENTS[r.research_assessment ?? 'unassessed'] ?? 'Not assessed')}</td><td>{num(r.evidence_count)}</td><td><button class="quiet" onclick={() => open(r)}>{tr('Open')}</button></td></tr>{/each}</tbody></table>
        <p class="muted">{tr('{shown} of {all} relationships', { shown: Math.min(seen.length, 500), all: list.length })}</p>
      {:else if app.entities.length > 1}<p class="note">{tr('No relationships yet. Make one, or look at the names that stand together.')}</p>{/if}
    {:else}
      <p class="muted">{tr('Entities that stand in the same passage. This is only a pointer: you choose what the relationship is, and the passage becomes its evidence.')}</p>
      <div class="row"><label class="field"><span>{tr('Text')}</span><select bind:value={where}><option value="">{tr('All texts')}</option>{#each app.documents as d (d.doc_id)}<option value={d.doc_id}>{d.label}</option>{/each}</select></label><label class="field" style="max-width: 15rem"><span>{tr('Together in at least … passages')}</span><input type="number" min="1" bind:value={least} /></label></div>
      {#each pairs as p (p.a + p.b)}
        {@const c = pairType[p.a + p.b]}
        <div class="card stack"><p><b>{c.flip ? p.b_name : p.a_name}</b> <span class="muted">{categoryName(c.flip ? p.b_category : p.a_category)}</span> · <b>{c.flip ? p.a_name : p.b_name}</b> <span class="muted">{categoryName(c.flip ? p.a_category : p.b_category)} · {tr('{count} passages', { count: p.passages })}</span></p>
          <p class="bn small">{p.text}</p>
          <div class="line"><select aria-label={tr('Type')} bind:value={c.type} style="width: 13rem">{@render typeOptions()}</select><button onclick={() => (c.flip = !c.flip)} title={tr('Turn round')} aria-label={tr('Turn round')}>⇄</button><button class="main" onclick={() => make(p)}>{tr('Make')}</button><button class="quiet" onclick={async () => { if (await attempt(() => call('not_related', { a: p.a, b: p.b })) !== undefined) pairs = pairs.filter((x) => x !== p); }}>{tr('Not related')}</button></div></div>
      {:else}<p class="note">{tr('No unrelated names stand together this often.')}</p>{/each}
    {/if}
  {/if}
</div>

<style>.ev { border-left: 3px solid var(--rule-strong); padding-left: .8rem; gap: .4rem; } .small { font-size: .98em; color: var(--muted); } td:last-child { text-align: right; }</style>
