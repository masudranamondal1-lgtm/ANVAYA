<script lang="ts">
  import { onMount } from 'svelte';
  import { call, download } from '../lib/api';
  import { app, attempt, num, openPassage, say, tr } from '../lib/app.svelte';
  import { CHECKS, DECISIONS, KINDS, RELATIONS, STANCES, UNDER, VOICES } from '../lib/labels';
  import type { Claim } from '../lib/types';
  import Quote from '../parts/Quote.svelte';
  import Tabs from '../parts/Tabs.svelte';

  type Tab = 'evidence' | 'map' | 'edit';
  let claims = $state<Claim[]>([]);
  let links = $state<any[]>([]);
  let id = $state<number | null>(app.params.claim ?? (+(sessionStorage.getItem('claim') ?? 0) || null));
  let tab = $state<Tab>('evidence');
  let evidence = $state<any[]>([]);
  let tree = $state<any[]>([]);
  let form = $state<Partial<Claim> | null>(null);
  let check = $state<{ checked: number; found: any[] } | null>(null);
  let patterns = $state<any[]>([]);
  let pat = $state({ id: 0, stance: 'for' });
  let join = $state({ relation: 'supports', to: 0 });
  const c = $derived(claims.find((x) => x.claim_id === id));
  const others = $derived(claims.filter((x) => x.claim_id !== id));
  const text = (n: number) => claims.find((x) => x.claim_id === n)?.statement ?? '';

  async function load() {
    const r = await attempt(() => call('claims'));
    if (!r) return;
    claims = r.claims; links = r.links;
    if (!claims.some((x) => x.claim_id === id)) id = claims[0]?.claim_id ?? null;
    if (id) { sessionStorage.setItem('claim', String(id)); [evidence, tree] = (await attempt(() => Promise.all([call('claim', { claim_id: id }), call('argument', { claim_id: id })]))) ?? [[], []]; }
  }
  onMount(() => { load(); call('patterns').then((p) => { patterns = p; pat.id = p[0]?.pattern_id ?? 0; }, () => {}); });
  function choose(n: number) { id = n; check = null; form = null; if (tab === 'edit') tab = 'evidence'; load(); }
  const start = () => { check = null; form = { statement: '', kind: 'claim', voice: 'researcher', voice_name: '', against_if: '', note: '', decision: 'open' }; };
  async function save() {
    const f = $state.snapshot(form)!;
    const pick = ({ claim_id, statement, kind, voice, voice_name, against_if, note, decision }: any) => ({ claim_id, statement, kind, voice, voice_name, against_if, note, decision });
    const n = await attempt(() => call('save_claim', pick(f)));
    if (n === undefined) return;
    form = null; id = n; tab = 'evidence';
    load();
  }
  async function act(name: string, args: object) { const ok = await attempt(() => call(name, args)); if (ok !== undefined) await load(); return ok !== undefined; }
  async function trash() { const n = id!; if (await act('trash_claim', { claim_id: n })) say(tr('The claim was moved to Trash.'), { undo: async () => { await call('trash_claim', { claim_id: n, restore: true }); id = n; await load(); } }); }
  const run = async () => { form = null; check = (await attempt(() => call('check_project'))) ?? null; };
</script>

<div class="split">
  <aside>
    <div class="line"><h1 class="grow">{tr('Claims')}</h1><button class="main" onclick={start}>{tr('New')}</button></div>
    <button class:on={!!check} onclick={run}>{tr('Check the project')}</button>
    {#each claims as x (x.claim_id)}
      <button class="claim" class:on={x.claim_id === id && !check && !form} onclick={() => choose(x.claim_id)}>
        <span class="muted">{tr(KINDS[x.kind])} · {tr(DECISIONS[x.decision])}</span><span>{x.statement}</span>
        <span class="muted">{tr('{n_for} for, {n_against} against', { n_for: x.n_for, n_against: x.n_against })}{#if x.bare}{' · '}<em>{tr('No evidence yet')}</em>{/if}</span></button>
    {/each}
  </aside>

  <div class="detail">
    {#snippet editor()}
      <form class="stack" onsubmit={(e) => { e.preventDefault(); save(); }}>
        <label class="field"><span>{tr('Statement')}</span><textarea bind:value={form!.statement} rows="3" required></textarea></label>
        <div class="row">
          <label class="field"><span>{tr('Kind')}</span><select bind:value={form!.kind}>{#each Object.entries(KINDS) as [k, v] (k)}<option value={k}>{tr(v)}</option>{/each}</select></label>
          <label class="field"><span>{tr('Whose claim is it')}</span><select bind:value={form!.voice}>{#each Object.entries(VOICES) as [k, v] (k)}<option value={k}>{tr(v)}</option>{/each}</select></label>
          <label class="field"><span>{tr('My decision')}</span><select bind:value={form!.decision}>{#each Object.entries(DECISIONS) as [k, v] (k)}<option value={k}>{tr(v)}</option>{/each}</select></label>
        </div>
        {#if form!.voice !== 'researcher'}<label class="field"><span>{tr('Name of the author, narrator or character')}</span><input bind:value={form!.voice_name} /></label>{/if}
        <label class="field"><span>{tr('What would count against it')}</span><input bind:value={form!.against_if} /></label>
        <label class="field"><span>{tr('Note (optional)')}</span><textarea bind:value={form!.note}></textarea></label>
        <div class="line"><button class="main">{tr('Save claim')}</button><button type="button" onclick={() => { form = null; if (tab === 'edit') tab = 'evidence'; }}>{tr('Cancel')}</button></div>
      </form>
    {/snippet}

    {#if form && !form.claim_id}<h2>{tr('Write a new claim')}</h2>{@render editor()}
    {:else if check}
      <h2>{tr('Check project')}</h2>
      {#if !check.found.some((f) => f.level === 'fault')}<p class="note good">{tr('{count} places checked. All quotations and counts still hold.', { count: check.checked })}</p>{/if}
      {#each check.found as f, i (i)}
        <div class="card stack fault" class:warn={f.level !== 'fault'}>
          <div><b>{tr(CHECKS[f.kind])}</b><p class="bn">{f.detail}</p>{#if f.claim && f.claim !== f.detail}<p class="muted">{f.claim}</p>{/if}</div>
          <div class="line">
            {#if f.passage_id}<button onclick={() => openPassage(f.doc_id, f.passage_id)}>{tr('Show')}</button>{/if}
            {#if f.place}<button onclick={async () => { await act('move_unit', { unit_id: f.id, start: f.place[0], end: f.place[1] }); run(); }}>{tr('Found nearby: move the mark there')}</button>{/if}
            {#if f.kind === 'count_changed'}<button onclick={async () => { await act('accept_counts', { claim_id: f.id }); run(); }}>{tr('I have looked: use the new count')}</button>{/if}
            {#if f.claim}<button onclick={() => choose(f.id)}>{tr('Go to the claim')}</button>{/if}
          </div>
        </div>
      {/each}
    {:else if c}
      <div><h2>{c.statement}</h2><p class="muted">{tr(KINDS[c.kind])} · {tr(VOICES[c.voice])}{c.voice_name ? ` (${c.voice_name})` : ''} · {tr(DECISIONS[c.decision])}</p>
        {#if c.against_if}<p><span class="muted">{tr('What would count against it')}:</span> {c.against_if}</p>{/if}{#if c.note}<p>{c.note}</p>{/if}</div>
      <Tabs bind:active={() => tab, (t) => { tab = t; form = t === 'edit' ? { ...c } : null; }} tabs={[['evidence', tr('Evidence')], ['map', tr('Argument map')], ['edit', tr('Change')]]} />
      {#if tab === 'evidence'}
        <div class="sides">
          {#each [['for', 'context'], ['against']] as stances, i (i)}
            {@const list = evidence.filter((e) => stances.includes(e.stance))}
            <section class="stack"><h3>{i ? tr('Against') : tr('For')}</h3>
              {#each list as e (e.evidence_id)}
                <div class="card stack ev">
                  {#if e.gone}<p class="note bad">{tr('Evidence for this claim is gone')}</p>{/if}
                  {#if e.pattern_id}<p><b>{e.pattern_name}</b>: {num(e.count_then ?? 0)}</p>{:else if e.match !== undefined}<Quote hit={e} small />{/if}
                  {#if e.note}<p>{e.note}</p>{/if}
                  <div class="line muted"><span class="grow">{e.title ?? ''}{e.stance === 'context' ? ` · ${tr('Context')}` : ''}</span>{#if e.passage_id}<button class="quiet" onclick={() => openPassage(e.doc_id, e.passage_id)}>{tr('Show')}</button>{/if}<button class="quiet danger" onclick={() => act('remove_evidence', { evidence_id: e.evidence_id })}>{tr('Remove')}</button></div>
                </div>
              {:else}<p class="muted">{tr('None yet')}</p>{/each}</section>
          {/each}
        </div>
        <p class="muted">{tr('To add a passage, select its words in the Reader and choose Analyse.')}</p>
        {#if patterns.length}
          <div class="row"><label class="field"><span>{tr('Add a kept pattern as evidence')}</span><select bind:value={pat.id}>{#each patterns as q (q.pattern_id)}<option value={q.pattern_id}>{q.name} · {num(q.result_count ?? 0)}</option>{/each}</select></label>
            <label class="field" style="max-width: 9rem"><span>{tr('It is')}</span><select bind:value={pat.stance}>{#each Object.entries(STANCES) as [k, v] (k)}<option value={k}>{tr(v)}</option>{/each}</select></label>
            <button onclick={() => act('add_evidence', { claim_id: id, stance: pat.stance, pattern_id: pat.id })}>{tr('Add')}</button></div>
        {/if}
      {:else if tab === 'map'}
        {#each tree as n, i (i)}
          <button class="node" class:obj={n.relation === 'objects'} class:bare={n.bare} style="margin-left: {Math.min(n.depth, 8) * 1.6}rem" onclick={() => n.claim.claim_id !== id && choose(n.claim.claim_id)}>
            <span>{#if n.relation}<b>{tr(UNDER[n.relation])}:</b>{' '}{/if}{n.claim.statement}</span>
            <span class="muted">{tr(KINDS[n.claim.kind])} · {tr(DECISIONS[n.claim.decision])} · {tr('{n_for} for, {n_against} against', { n_for: n.claim.n_for, n_against: n.claim.n_against })}{n.bare ? ` · ${tr('No evidence yet')}` : ''}</span></button>
        {/each}
        <div><button onclick={() => download('argument_report', { claim_id: id, lang: app.settings.language })}>{tr('Download with every passage quoted (Markdown)')}</button></div>
        {#if others.length}
          <div class="row"><label class="field" style="max-width: 11rem"><span>{tr('This claim')}</span><select bind:value={join.relation}>{#each Object.entries(RELATIONS) as [k, v] (k)}<option value={k}>{tr(v)}</option>{/each}</select></label>
            <label class="field"><span>{tr('The other claim')}</span><select value={others.some((o) => o.claim_id === join.to) ? join.to : others[0].claim_id} onchange={(e) => (join.to = +e.currentTarget.value)}>{#each others as o (o.claim_id)}<option value={o.claim_id}>{o.statement}</option>{/each}</select></label>
            <button onclick={() => act('link_claims', { source: id, target: others.some((o) => o.claim_id === join.to) ? join.to : others[0].claim_id, relation: join.relation })}>{tr('Join')}</button></div>
        {/if}
        {#each links.filter((l) => l.source_claim_id === id || l.target_claim_id === id) as l (l.link_id)}
          <div class="line"><span class="grow">{text(l.source_claim_id)} — <em>{tr(RELATIONS[l.relation])}</em> — {text(l.target_claim_id)}</span><button class="quiet danger" onclick={() => act('unlink_claims', { link_id: l.link_id })}>{tr('Separate')}</button></div>
        {/each}
      {:else if form}{@render editor()}<div><button class="danger" onclick={trash}>{tr('Move to Trash')}</button></div>{/if}
    {:else}<p class="note">{tr('No claims yet. Write one, or begin from a passage in the Reader or a pattern in the Workbench.')}</p>{/if}
  </div>
</div>

<style>
  .split { display: grid; grid-template-columns: 19rem minmax(0, 1fr); height: 100%; }
  aside { border-right: 1px solid var(--rule); padding: 1.6rem 1rem; overflow-y: auto; display: flex; flex-direction: column; gap: .5rem; }
  .detail { overflow-y: auto; padding: 1.8rem 2rem 3rem; display: flex; flex-direction: column; gap: 1.1rem; }
  .claim { flex-direction: column; align-items: flex-start; text-align: left; gap: .1rem; padding: .5rem .7rem; } .on { background: var(--accent-soft); border-color: var(--accent); }
  .sides { display: grid; grid-template-columns: 1fr 1fr; gap: 1.2rem; } .ev { gap: .4rem; } .ev .quiet { min-height: 0; }
  .node { flex-direction: column; align-items: flex-start; text-align: left; gap: 0; border-left: 4px solid var(--accent); } .node.bare { border-left-color: var(--ochre); } .node.obj { border-left-color: var(--danger); }
  .fault { border-left: 4px solid var(--danger); } .fault.warn { border-left-color: var(--ochre); }
</style>
