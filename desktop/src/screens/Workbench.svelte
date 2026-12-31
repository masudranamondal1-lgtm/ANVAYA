<script lang="ts">
  import { app, tr } from '../lib/app.svelte';
  import Scope from '../parts/Scope.svelte';
  import Tabs from '../parts/Tabs.svelte';
  import Compare from './workbench/Compare.svelte';
  import Methods from './workbench/Methods.svelte';
  import Patterns from './workbench/Patterns.svelte';
  import Sample from './workbench/Sample.svelte';
  import Suggestions from './workbench/Suggestions.svelte';
  import Whole from './workbench/Whole.svelte';
  type Tab = 'suggest' | 'patterns' | 'sample' | 'whole' | 'compare' | 'methods';
  let tab = $state<Tab>(app.params.tab ?? (sessionStorage.getItem('workbench') as Tab) ?? 'suggest');
  $effect(() => sessionStorage.setItem('workbench', tab));
</script>

<div class="screen">
  <h1>{tr('Workbench')}</h1>
  <p class="muted">{tr('Mark words, phrases, sentences and paragraphs in the Reader. Here you review what the rules propose, count, compare and sample.')}</p>
  <Tabs bind:active={tab} tabs={[['suggest', tr('Suggestions')], ['patterns', tr('Patterns')], ['sample', tr('Sample')], ['whole', tr('Texts and sections')], ['compare', tr('Compare versions')], ['methods', tr('Methods')]]} />
  {#if ['suggest', 'patterns', 'sample'].includes(tab)}<div style="max-width: 26rem"><Scope /></div>{/if}
  {#if tab === 'suggest'}<Suggestions />{:else if tab === 'patterns'}<Patterns />{:else if tab === 'sample'}<Sample />{:else if tab === 'whole'}<Whole />{:else if tab === 'compare'}<Compare />{:else}<Methods />{/if}
</div>
