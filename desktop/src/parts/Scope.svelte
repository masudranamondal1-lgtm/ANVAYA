<script lang="ts">
  import { app, tr } from '../lib/app.svelte';
  let { onchange }: { onchange?: () => void } = $props();
</script>

<label class="field scope"><span>{tr('Texts')}</span>
  <select bind:value={app.scope} onchange={() => onchange?.()}>
    <option value="all">{tr('All texts')}</option>
    {#each app.projects as p (p.project_id)}
      {@const corpora = app.corpora.filter((c) => c.project_id === p.project_id)}
      <optgroup label={p.name}>
        <option value="p:{p.project_id}">{tr('Whole project: {name}', { name: p.name })}</option>
        {#each corpora as c (c.corpus_id)}
          <option value="c:{c.corpus_id}">{tr('Corpus: {name}', { name: c.name })}</option>
          {#each app.documents.filter((d) => d.corpus_id === c.corpus_id) as d (d.doc_id)}<option value="d:{d.doc_id}">&nbsp;&nbsp;{d.title}</option>{/each}
        {/each}
      </optgroup>
    {/each}
  </select>
</label>
