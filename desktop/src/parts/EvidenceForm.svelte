<script lang="ts">
  import { call } from '../lib/api';
  import { attempt, go, say, tr } from '../lib/app.svelte';
  import { KINDS, STANCES } from '../lib/labels';
  import type { Claim, Place } from '../lib/types';
  let { place }: { place: Place } = $props();
  let claims = $state<Claim[] | null>(null);
  let id = $state<number | null>(null);
  let stance = $state('for');
  let note = $state('');
  $effect(() => { attempt(() => call('claims')).then((c) => { claims = c?.claims ?? []; id ??= claims![0]?.claim_id ?? null; }); });
  async function add() {
    if (await attempt(() => call('add_evidence', { claim_id: id, stance, note, unit: place })) !== undefined) { note = ''; say(tr('Added to the claim.')); }
  }
</script>

{#if claims?.length}
  <div class="stack">
    <label class="field"><span>{tr('Claim')}</span><select bind:value={id}>{#each claims as c (c.claim_id)}<option value={c.claim_id}>{tr(KINDS[c.kind])} · {c.statement}</option>{/each}</select></label>
    <div class="line">{#each Object.entries(STANCES) as [k, v] (k)}<label class="check"><input type="radio" bind:group={stance} value={k} />{tr(v)}</label>{/each}</div>
    <label class="field"><span>{tr('Why (optional)')}</span><input bind:value={note} /></label>
    <div><button onclick={add}>{tr('Add as evidence')}</button></div>
  </div>
{:else if claims}
  <p class="muted">{tr('There are no claims yet.')} <button class="quiet" onclick={() => go('claims')}>{tr('Write a claim')}</button></p>
{/if}
