<script lang="ts">
  import { onMount, tick, untrack } from 'svelte';
  import List from '@lucide/svelte/icons/list';
  import X from '@lucide/svelte/icons/x';
  import { call } from '../lib/api';
  import { app, attempt, categoryName, featureName, go, loadEntities, num, say, saveSettings, themeIndex, tr } from '../lib/app.svelte';
  import { EDIT_KINDS, LEVELS } from '../lib/labels';
  import Pager from '../parts/Pager.svelte';
  import Selected from './reader/Selected.svelte';
  import MentionPanel from './reader/MentionPanel.svelte';

  type Chosen = { passage_id: string; start: number; end: number; text: string };
  let data = $state<any>(null);
  let page = $state(1);
  let chosen = $state<Chosen | null>(null);
  let clicked = $state<string[]>([]);
  let side = $state<'' | 'outline' | 'log'>('');
  let headings = $state<any[]>([]);
  let log = $state<any>(null);
  let focus = $state<string | null>(null);
  let show = $state({ entity: true, analysis: true, comment: true });
  let book = $state<HTMLElement>();
  let turn = 0;

  async function load(pid: string | null = null, keepPlace = false) {
    if (!app.doc) return;
    const mine = ++turn;
    const top = book?.scrollTop ?? 0;
    const r = await attempt(() => call('reader_page', { doc_id: app.doc, page, passage_id: pid }));
    if (mine !== turn || !r) return;
    data = r;
    page = r.page;
    sessionStorage.setItem(`reader.${app.doc}`, String(page));
    await tick();
    if (pid) { focus = pid; book?.querySelector(`[data-pid="${CSS.escape(pid)}"]`)?.scrollIntoView({ block: 'center' }); }
    else book?.scrollTo(0, keepPlace ? top : 0);
    if (side === 'log') loadLog();
  }
  function openDoc(pid: string | null = null) {
    close(); data = null; headings = []; focus = null;
    page = +(sessionStorage.getItem(`reader.${app.doc}`) ?? 1);
    load(pid);
    if (side === 'outline') loadOutline();
  }
  $effect(() => { app.visit; untrack(() => openDoc(app.params.pid ?? null)); });

  const loadOutline = async () => { headings = (await attempt(() => call('outline', { doc_id: app.doc }))) ?? []; };
  const loadLog = async () => { log = await attempt(() => call('corrections', { doc_id: app.doc })); };
  function toggle(which: 'outline' | 'log') { side = side === which ? '' : which; if (side) { close(false); which === 'outline' ? loadOutline() : loadLog(); } }
  function close(all = true) { chosen = null; clicked = []; (CSS as any).highlights?.delete('chosen'); if (all) getSelection()?.removeAllRanges(); }

  // ---------------------------------------------------------------- selecting. Positions count whole characters, as the database does.
  const length = (s: string) => Array.from(s).length;
  function offset(p: Element, node: Node, at: number) { const r = document.createRange(); r.setStart(p, 0); r.setEnd(node, at); return length(r.toString()); }
  function picked() {
    const s = getSelection();
    if (!s || s.isCollapsed || !s.rangeCount) return;
    const r = s.getRangeAt(0);
    const p = (r.startContainer.parentElement as Element)?.closest('[data-pid]');
    if (!p || !book?.contains(p)) return;
    if (!p.contains(r.endContainer)) {                       // a selection running into the next paragraph stops at this one
      if (r.endOffset === 0) r.setEnd(p, p.childNodes.length); else { say(tr('Select words within one paragraph.')); return; }
    }
    let start = offset(p, r.startContainer, r.startOffset), text = r.toString();
    start += length(text) - length(text.trimStart());
    text = text.trim();
    if (!text) return;
    chosen = { passage_id: (p as HTMLElement).dataset.pid!, start, end: start + length(text), text };
    clicked = []; side = '';
    const H = (window as any).Highlight;                     // keeps the words marked while you type in the panel
    if (H) (CSS as any).highlights.set('chosen', new H(r.cloneRange()));
  }
  function click(keys: string[]) { if (getSelection()?.isCollapsed && keys.length) { chosen = null; (CSS as any).highlights?.delete('chosen'); side = ''; clicked = keys; } }

  const visible = (keys: string[]) => keys.filter((k) => show[data.marks[k]?.kind as keyof typeof show]);
  const kindOf = (keys: string[], kind: string) => keys.map((k) => data.marks[k]).find((m) => m.kind === kind);
  function style(keys: string[]) { const e = kindOf(keys, 'entity'); return e ? `--cat:${e.colours[themeIndex()]}` : ''; }
  const title = (keys: string[]) => keys.map((k) => { const m = data.marks[k]; return m.kind === 'entity' ? `${m.name} · ${categoryName(m.category)}` : m.kind === 'comment' ? m.body : featureName(m.method_id, m.category, m.value); }).join('\n');

  async function changed(message?: string, undo?: () => unknown) {
    close();
    await load(null, true);
    loadEntities().catch(() => {});
    if (message) say(message, undo ? { undo: async () => { await undo(); await load(null, true); } } : {});
  }
  async function removeMark(id: number) { await attempt(() => call('remove_mark', { feature_id: id })); changed(tr('The mark was removed.'), () => call('remove_mark', { feature_id: id, restore: true })); }
  async function removeComment(id: number) { await attempt(() => call('remove_comment', { comment_id: id })); changed(tr('The comment was removed.'), () => call('remove_comment', { comment_id: id, restore: true })); }
  async function undoEdit(e: any) { if (await attempt(() => call('undo_correction', { ...(e.batch_id ? { batch_id: e.batch_id } : { edit_id: e.edit_id }), redo: !!e.undone_at })) !== undefined) load(null, true); }

  function key(e: KeyboardEvent) {
    if (e.key === 'Escape') { close(); side = ''; }
    if (e.altKey && (e.key === 'ArrowRight' || e.key === 'ArrowLeft') && data) { const n = page + (e.key === 'ArrowRight' ? 1 : -1); if (n >= 1 && n <= data.pages) { page = n; close(); load(); } e.preventDefault(); }
  }
  onMount(() => () => (CSS as any).highlights?.delete('chosen'));
  const size = (d: number) => saveSettings({ reading_font_size: Math.round(Math.min(1.5, Math.max(0.8, app.settings.reading_font_size + d)) * 100) / 100 });
  const panel = $derived(!!chosen || clicked.length > 0 || side === 'log');
</script>

<svelte:window onkeydown={key} />

{#if !app.documents.length}
  <div class="screen"><h1>{tr('Reader')}</h1><p>{tr('There are no texts yet.')} <button class="quiet" onclick={() => go('library')}>{tr('Import a text')}</button></p></div>
{:else}
  <div class="reader">
    <header>
      <button class="icon" aria-pressed={side === 'outline'} onclick={() => toggle('outline')} title={tr('Contents')} aria-label={tr('Contents')}><List size={17} /></button>
      <select class="doc" value={app.doc} aria-label={tr('Text')} onchange={(e) => { app.doc = e.currentTarget.value; openDoc(); }}>{#each app.documents as d (d.doc_id)}<option value={d.doc_id}>{d.label}{d.author ? ` · ${d.author}` : ''}</option>{/each}</select>
      <span class="grow"></span>
      {#each [['entity', tr('Entities')], ['analysis', tr('Analysis')], ['comment', tr('Comments')]] as [k, name] (k)}<label class="check"><input type="checkbox" bind:checked={show[k as keyof typeof show]} />{name}</label>{/each}
      <span class="line sizes"><button class="icon" onclick={() => size(-0.05)} aria-label={tr('Smaller letters')}>A−</button><button class="icon" onclick={() => size(0.05)} aria-label={tr('Larger letters')}>A+</button></span>
      <button aria-pressed={side === 'log'} onclick={() => toggle('log')}>{tr('Changes')}</button>
      {#if data}<Pager bind:page pages={data.pages} onchange={() => { close(); load(); }} />{/if}
    </header>
    <div class="body" class:left={side === 'outline'} class:right={panel}>
      {#if side === 'outline'}
        <aside class="outline">
          {#each headings as h (h.passage_id)}<button class="quiet bn" style="padding-left: {h.level * 0.7}rem" onclick={() => load(h.passage_id)}>{h.text}</button>{:else}<p class="muted">{tr('This text has no headings.')}</p>{/each}
        </aside>
      {/if}
      <!-- svelte-ignore a11y_no_static_element_interactions -->
      <div class="book" bind:this={book} onmouseup={() => setTimeout(picked)} onkeyup={(e) => e.shiftKey && picked()} style="--size: {app.settings.reading_font_size}rem; --lh: {app.settings.reading_line_height}; --width: {app.settings.reading_width}px" lang="bn">
        {#if data}
          <div class="page">
            {#each data.passages as p (p.id)}
              <div class="passage" class:head={p.type === 'heading'} class:focus={focus === p.id}>
                <span class="n">{p.number ? num(p.number) : ''}</span>
                <svelte:element this={p.type === 'heading' ? 'h2' : 'p'} data-pid={p.id} class={p.type}>{#each p.pieces as [text, at, keys] (at)}{@const seen = visible(keys)}{#if seen.length}<!-- svelte-ignore a11y_click_events_have_key_events --><span role="button" tabindex="0" class="m" class:e={kindOf(seen, 'entity')} class:a={kindOf(seen, 'analysis')} class:c={kindOf(seen, 'comment')} style={style(seen)} title={title(seen)} onclick={() => click(seen)} onkeydown={(e) => e.key === 'Enter' && (clicked = seen)}>{text}</span>{:else}{text}{/if}{/each}</svelte:element>
                {#if visible(p.whole).length}<div class="whole">{#each visible(p.whole) as k (k)}<button class="chip" onclick={() => { close(); clicked = [k]; }}>{title([k])}</button>{/each}</div>{/if}
              </div>
            {/each}
          </div>
        {/if}
      </div>
      {#if panel}
        <aside class="panel">
          <button class="quiet icon shut" onclick={() => { close(); side = ''; }} aria-label={tr('Close')}><X size={17} /></button>
          {#if chosen}
            {#key `${chosen.passage_id}:${chosen.start}:${chosen.end}`}<Selected {chosen} onchanged={changed} />{/key}
          {:else if side === 'log'}
            <h2>{tr('Changes to this text')}</h2>
            {#if log}
              {#each log.edits as e (e.edit_id)}
                <div class="card entry" class:undone={e.undone_at}>
                  <p class="bn"><del>{e.old_text}</del> → <ins>{e.new_text || '∅'}</ins></p>
                  <p class="muted">{tr(EDIT_KINDS[e.kind] ?? 'Other')} · {e.reason}</p>
                  <div class="line"><button class="quiet" onclick={() => load(e.passage_id)}>{tr('Show')}</button><button class="quiet" onclick={() => undoEdit(e)}>{e.undone_at ? tr('Do it again') : e.batch_id ? tr('Undo this group') : tr('Undo')}</button></div>
                </div>
              {:else}<p class="muted">{tr('The text is as it was imported.')}</p>{/each}
              {#if log.comments.length}<h3>{tr('Comments')}</h3>{#each log.comments as c (c.comment_id)}<div class="card entry"><p class="bn">“{c.quoted}”</p><p>{c.body}</p><button class="quiet" onclick={() => load(c.passage_id)}>{tr('Show')}</button></div>{/each}{/if}
            {/if}
          {:else}
            {#each clicked as k (k)}
              {@const m = data.marks[k]}
              {#if m?.kind === 'entity'}<MentionPanel id={k} onchanged={changed} />
              {:else if m?.kind === 'analysis'}<div class="card entry"><b>{featureName(m.method_id, m.category, m.value)}</b><p class="muted">{tr(LEVELS[m.level])}{m.note ? ` · ${m.note}` : ''}</p><button class="quiet danger" onclick={() => removeMark(m.feature_id)}>{tr('Remove this mark')}</button></div>
              {:else if m}<div class="card entry"><p class="bn">“{m.quoted}”</p><p>{m.body}</p><button class="quiet danger" onclick={() => removeComment(m.comment_id)}>{tr('Remove this comment')}</button></div>{/if}
            {/each}
          {/if}
        </aside>
      {/if}
    </div>
  </div>
{/if}

<style>
  .reader { height: 100%; display: flex; flex-direction: column; }
  header { display: flex; align-items: center; gap: .7rem; padding: .55rem 1rem; border-bottom: 1px solid var(--rule); flex-wrap: wrap; }
  .doc { width: auto; max-width: 24rem; min-width: 9rem; } .sizes { gap: .2rem; flex-wrap: nowrap; }
  [aria-pressed='true'] { background: var(--accent-soft); border-color: var(--accent); }
  .body { flex: 1; min-height: 0; display: grid; grid-template-columns: minmax(0, 1fr); }
  .body.left { grid-template-columns: 15rem minmax(0, 1fr); } .body.right { grid-template-columns: minmax(0, 1fr) 23.5rem; }
  .book { overflow-y: auto; padding: 2rem 1.5rem 5rem; }
  .page { max-width: var(--width); margin: 0 auto; }
  .passage { position: relative; padding: .1rem 0 .1rem 3rem; margin-bottom: .75rem; border-radius: 5px; }
  .passage.focus { background: color-mix(in srgb, var(--highlight) 38%, transparent); }
  .n { position: absolute; left: 0; width: 2.2rem; text-align: right; color: var(--muted); font-size: .78rem; line-height: calc(var(--size) * var(--lh)); user-select: none; }
  p, .passage h2 { font: 400 var(--size)/var(--lh) 'Noto Serif Bengali', 'Source Serif 4', serif; white-space: pre-line; overflow-wrap: anywhere; }
  .passage h2 { font-family: 'Tiro Bangla', 'Source Serif 4', serif; font-size: calc(var(--size) * 1.3); margin-top: 1.2rem; }
  p.blockquote { border-left: 3px solid var(--rule); padding-left: 1rem; } p.list_item::before { content: '• '; position: absolute; margin-left: -.9rem; }
  .m { cursor: pointer; border-radius: 2px; }
  .m.e { background: color-mix(in srgb, var(--cat) 17%, transparent); box-shadow: inset 0 -2px var(--cat); }
  .m.a { text-decoration: underline dotted var(--accent) 2px; text-underline-offset: .3em; }
  .m.c { background: var(--highlight); }
  .whole { display: flex; gap: .3rem; flex-wrap: wrap; padding-top: .2rem; } .whole button { min-height: 0; }
  aside { overflow-y: auto; padding: 1rem; }
  .outline { border-right: 1px solid var(--rule); } .outline button { display: block; width: 100%; text-align: left; min-height: 0; padding-block: .2rem; color: var(--text); }
  .panel { border-left: 1px solid var(--rule); background: var(--card); position: relative; display: flex; flex-direction: column; gap: .8rem; }
  .panel p { font: inherit; } .panel p.bn { font-family: 'Noto Serif Bengali', serif; }
  .shut { position: absolute; top: .6rem; right: .6rem; z-index: 2; }
  .entry { background: var(--bg); display: flex; flex-direction: column; gap: .25rem; align-items: flex-start; padding: .6rem .8rem; }
  .undone { opacity: .6; } del { color: var(--danger); } ins { color: var(--accent-text); text-decoration: none; }
</style>
