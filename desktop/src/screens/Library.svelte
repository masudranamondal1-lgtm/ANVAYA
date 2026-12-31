<script lang="ts">
  import FileUp from '@lucide/svelte/icons/file-up';
  import { call, upload } from '../lib/api';
  import { app, attempt, go, loadLibrary, num, openPassage, say, tr } from '../lib/app.svelte';
  import type { Doc } from '../lib/types';

  type Item = { n: number; file: File; state: 'reading' | 'ready' | 'failed' | 'saving'; error?: string; key?: string; title: string; author: string; notes: string[]; grade: string; passages: number; already: string | null; anyway: boolean; preview: { heading: boolean; text: string }[]; pdf: boolean };
  let items = $state<Item[]>([]);
  let corpus = $state<number | null>(null);
  let language = $state('');
  let pageHeadings = $state(false);
  let over = $state(false);
  let editing = $state<Doc | null>(null);
  let newProject = $state<string | null>(null);
  let newCorpus = $state<Record<number, string>>({});
  let picker: HTMLInputElement;
  let count = 0;

  $effect(() => { if (corpus === null || !app.corpora.some((c) => c.corpus_id === corpus)) corpus = app.corpora[0]?.corpus_id ?? null; });
  const savable = $derived(items.filter((i) => i.state === 'ready' && !i.already && (i.grade !== 'bad' || i.anyway) && i.title.trim()));

  async function read(item: Item) {
    item.state = 'reading';
    try {
      const r = await upload(item.file, pageHeadings);
      Object.assign(item, r, { title: item.title || r.title, state: 'ready' });
    } catch (e) { item.state = 'failed'; item.error = (e as Error).message; }
  }
  async function add(files: FileList | null) {
    for (const file of files ?? []) {
      items.push({ n: ++count, file, state: 'reading', title: '', author: '', notes: [], grade: 'good', passages: 0, already: null, anyway: false, preview: [], pdf: /\.pdf$/i.test(file.name) });
      await read(items[items.length - 1]);
    }
  }
  function drop(item: Item) { if (item.key) call('drop_import', { key: item.key }).catch(() => {}); items = items.filter((i) => i.n !== item.n); }
  async function save() {
    let done = 0, last = '';
    for (const item of savable) {
      item.state = 'saving';
      try { last = await call('save_import', { key: item.key, title: item.title, author: item.author, language, corpus_id: corpus }); done++; items = items.filter((i) => i.n !== item.n); }
      catch (e) { item.state = 'failed'; item.error = (e as Error).message; }
    }
    await attempt(loadLibrary);
    if (done === 1) say(tr('The text is in the library.'), {});
    else if (done) say(tr('{count} texts are in the library.', { count: done }));
    if (done) app.doc = last;
  }
  async function trash(d: Doc) {
    if (await attempt(() => call('trash_document', { doc_id: d.doc_id })) === undefined) return;
    await loadLibrary();
    say(tr('{name} was moved to Trash.', { name: d.title }), { undo: async () => { await call('trash_document', { doc_id: d.doc_id, restore: true }); await loadLibrary(); } });
  }
  async function saveDoc() {
    const d = editing!;
    if (await attempt(() => call('save_document', { doc_id: d.doc_id, title: d.title, author: d.author ?? '', language: d.language ?? '', publication_info: d.publication_info ?? '', corpus_id: d.corpus_id })) === undefined) return;
    editing = null;
    await loadLibrary();
  }
  async function make(name: string, args: object) { const ok = await attempt(() => call(name, args)); if (ok !== undefined) await loadLibrary(); return ok !== undefined; }
</script>

<div class="screen">
  <h1>{tr('Library and import')}</h1>

  <section class="drop" class:over role="group" aria-label={tr('Import')} ondragover={(e) => { e.preventDefault(); over = true; }} ondragleave={() => (over = false)}
    ondrop={(e) => { e.preventDefault(); over = false; add(e.dataTransfer?.files ?? null); }}>
    <FileUp size={26} strokeWidth={1.4} />
    <div class="grow"><b>{tr('Drop Word, PDF, Markdown or text files here')}</b><p class="muted">{tr('You see how each one was read before anything is saved.')}</p></div>
    <button class="main" onclick={() => picker.click()}>{tr('Choose files')}</button>
    <input bind:this={picker} type="file" multiple hidden accept=".docx,.pdf,.md,.markdown,.txt" onchange={(e) => { add(e.currentTarget.files); }} onclick={(e) => (e.currentTarget.value = '')} />
  </section>

  {#if items.length}
    <section class="stack">
      <div class="row">
        <label class="field"><span>{tr('Save in')}</span><select bind:value={corpus}>{#each app.corpora as c (c.corpus_id)}<option value={c.corpus_id}>{app.projects.find((p) => p.project_id === c.project_id)?.name} › {c.name}</option>{/each}</select></label>
        <label class="field"><span>{tr('Language')}</span><input bind:value={language} placeholder={tr('e.g. Bengali')} /></label>
        <button class="main" disabled={!savable.length} onclick={save}>{tr('Save {count} text(s)', { count: savable.length })}</button>
      </div>
      {#if items.some((i) => i.pdf)}
        <label class="check"><input type="checkbox" bind:checked={pageHeadings} onchange={() => items.filter((i) => i.pdf).forEach(read)} />{tr('PDF: keep the page numbers, as a heading for each page')}</label>
      {/if}
      {#each items as item (item.n)}
        <article class="card stack">
          <div class="line"><b class="grow">{item.file.name}</b>{#if item.state === 'ready'}<span class="muted">{tr('{count} passages', { count: item.passages })}</span>{/if}<button class="quiet" onclick={() => drop(item)}>{tr('Remove')}</button></div>
          {#if item.state === 'reading' || item.state === 'saving'}<p class="muted" role="status">{item.state === 'reading' ? tr('Reading…') : tr('Saving…')}</p>
          {:else if item.state === 'failed'}<p class="note bad">{item.error}</p>
          {:else}
            {#if item.already}<p class="note check">{tr('This text is already in the library, or in its Trash: {name}', { name: item.already })}</p>{/if}
            {#if item.notes.length}<div class="note {item.grade === 'good' ? '' : item.grade}">{#each item.notes as n (n)}<p>{n}</p>{/each}</div>{/if}
            {#if !item.already}
              <div class="row"><label class="field"><span>{tr('Title')}</span><input bind:value={item.title} /></label><label class="field"><span>{tr('Author')}</span><input bind:value={item.author} /></label></div>
              <details open={item.grade !== 'good'}><summary>{tr('Preview: compare it with the original before saving')}</summary><div class="preview bn" lang="bn">{#each item.preview as p, i (i)}<p class:head={p.heading}>{p.text}</p>{/each}</div></details>
              {#if item.grade === 'bad'}<label class="check"><input type="checkbox" bind:checked={item.anyway} />{tr('Import this file anyway')}</label>{/if}
            {/if}
          {/if}
        </article>
      {/each}
    </section>
  {/if}

  {#each app.projects as p (p.project_id)}
    <section class="stack">
      <h2>{p.name}</h2>
      {#each app.corpora.filter((c) => c.project_id === p.project_id) as c (c.corpus_id)}
        {@const docs = app.documents.filter((d) => d.corpus_id === c.corpus_id)}
        <div class="card">
          <h3>{c.name} <span class="muted">· {tr('{count} text(s)', { count: docs.length })}</span></h3>
          {#if docs.length}
            <table><tbody>
              {#each docs as d (d.doc_id)}
                <tr>
                  <td class="name"><button class="quiet open" onclick={() => openPassage(d.doc_id, null)}>{d.title}</button><span class="muted">{[d.author, d.doc_id].filter(Boolean).join(' · ')}</span></td>
                  <td class="muted">{tr('{count} passages', { count: d.passages })}</td>
                  <td class="muted">{tr('{count} annotations', { count: d.mentions })}</td>
                  <td class="acts"><button class="quiet" onclick={() => go('review', { doc: d.doc_id })}>{tr('Names')}</button><button class="quiet" onclick={() => (editing = { ...d })}>{tr('Edit')}</button><button class="quiet danger" onclick={() => trash(d)}>{tr('Trash')}</button></td>
                </tr>
                {#if editing?.doc_id === d.doc_id}
                  <tr><td colspan="4"><form class="stack" onsubmit={(e) => { e.preventDefault(); saveDoc(); }}>
                    <div class="row"><label class="field"><span>{tr('Title')}</span><input bind:value={editing.title} required /></label><label class="field"><span>{tr('Author')}</span><input bind:value={editing.author} /></label><label class="field"><span>{tr('Language')}</span><input bind:value={editing.language} /></label></div>
                    <div class="row"><label class="field"><span>{tr('Publication information')}</span><input bind:value={editing.publication_info} /></label>
                      <label class="field"><span>{tr('Corpus')}</span><select bind:value={editing.corpus_id}>{#each app.corpora as k (k.corpus_id)}<option value={k.corpus_id}>{app.projects.find((x) => x.project_id === k.project_id)?.name} › {k.name}</option>{/each}</select></label></div>
                    <div class="line"><button class="main">{tr('Save')}</button><button type="button" onclick={() => (editing = null)}>{tr('Cancel')}</button></div>
                  </form></td></tr>
                {/if}
              {/each}
            </tbody></table>
          {/if}
        </div>
      {/each}
      {#if newCorpus[p.project_id] === undefined}<div><button class="quiet" onclick={() => (newCorpus[p.project_id] = '')}>{tr('+ New corpus')}</button></div>
      {:else}<form class="row small" onsubmit={async (e) => { e.preventDefault(); if (await make('add_corpus', { project_id: p.project_id, name: newCorpus[p.project_id] })) delete newCorpus[p.project_id]; }}>
        <label class="field"><span>{tr('Name of the corpus')}</span><input bind:value={newCorpus[p.project_id]} /></label><button>{tr('Add')}</button></form>{/if}
    </section>
  {/each}
  {#if newProject === null}<div><button onclick={() => (newProject = '')}>{tr('+ New project')}</button></div>
  {:else}<form class="row small" onsubmit={async (e) => { e.preventDefault(); if (await make('add_project', { name: newProject })) newProject = null; }}>
    <label class="field"><span>{tr('Name of the project')}</span><input bind:value={newProject} /></label><button>{tr('Add')}</button></form>{/if}
</div>

<style>
  .drop { display: flex; align-items: center; gap: 1rem; border: 1.5px dashed var(--rule-strong); border-radius: 9px; padding: 1.1rem 1.3rem; }
  .drop.over { border-color: var(--accent); background: var(--accent-soft); }
  .preview { max-height: 19rem; overflow: auto; border-top: 1px solid var(--rule); margin-top: .5rem; padding-top: .5rem; white-space: pre-line; display: flex; flex-direction: column; gap: .6rem; }
  .preview .head { font-weight: 600; }
  .name { width: 55%; } .name .muted { display: block; }
  .open { padding: 0; min-height: 0; text-align: left; font-size: 1.02rem; }
  .acts { white-space: nowrap; text-align: right; }
  tr:last-child td { border-bottom: 0; }
  td { vertical-align: middle; }
  .small { max-width: 26rem; flex-wrap: nowrap; }
</style>
