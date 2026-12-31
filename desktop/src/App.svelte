<script lang="ts">
  import { onMount, untrack } from 'svelte';
  import Library from '@lucide/svelte/icons/library';
  import BookOpen from '@lucide/svelte/icons/book-open';
  import Search from '@lucide/svelte/icons/search';
  import Tags from '@lucide/svelte/icons/tags';
  import Link2 from '@lucide/svelte/icons/link-2';
  import Shapes from '@lucide/svelte/icons/shapes';
  import Layers from '@lucide/svelte/icons/layers';
  import Scale from '@lucide/svelte/icons/scale';
  import ChartBar from '@lucide/svelte/icons/chart-column';
  import Waypoints from '@lucide/svelte/icons/waypoints';
  import MapIcon from '@lucide/svelte/icons/map';
  import Network from '@lucide/svelte/icons/network';
  import BookA from '@lucide/svelte/icons/book-a';
  import Download from '@lucide/svelte/icons/download';
  import Trash from '@lucide/svelte/icons/trash-2';
  import Settings from '@lucide/svelte/icons/settings';
  import X from '@lucide/svelte/icons/x';
  import { app, attempt, dismiss, go, start, tr } from './lib/app.svelte';
  import LibraryScreen from './screens/Library.svelte';
  import Reader from './screens/Reader.svelte';
  import SearchScreen from './screens/Search.svelte';
  import Review from './screens/Review.svelte';
  import Relations from './screens/Relations.svelte';
  import Workbench from './screens/Workbench.svelte';
  import Claims from './screens/Claims.svelte';
  import SettingsScreen from './screens/Settings.svelte';
  import OldPage from './screens/OldPage.svelte';

  const SCREENS: Record<string, any> = { library: LibraryScreen, reader: Reader, search: SearchScreen, review: Review, relations: Relations, workbench: Workbench, claims: Claims, settings: SettingsScreen };
  const Screen = $derived(SCREENS[app.page]);
  const groups = $derived<[string, [string, string, any][]][]>([
    [tr('Texts'), [['library', tr('Library and import'), Library], ['reader', tr('Reader'), BookOpen], ['search', tr('Search'), Search]]],
    [tr('Annotation'), [['review', tr('Names to review'), Tags], ['relations', tr('Relationships'), Link2], ['old:page_entities', tr('Entities'), Shapes]]],
    [tr('Analysis'), [['workbench', tr('Workbench'), Layers], ['claims', tr('Claims'), Scale], ['old:page_text_analysis', tr('Text statistics'), ChartBar], ['old:page_network_analysis', tr('Networks'), Waypoints], ['old:page_spatial_analysis', tr('Maps'), MapIcon]]],
    [tr('Project'), [['old:page_taxonomy_manager', tr('Taxonomy'), Network], ['old:page_lexicon', tr('Word lists'), BookA], ['old:page_export', tr('Export'), Download], ['old:page_trash', tr('Trash'), Trash], ['settings', tr('Settings'), Settings]]],
  ]);

  onMount(() => { start().catch((e) => (app.failed = e.message)); });
  let main = $state<HTMLElement>();
  $effect(() => { app.visit; untrack(() => main?.scrollTo(0, 0)); });

  function key(e: KeyboardEvent) {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); go('search', { focus: true }); }
  }
</script>

<svelte:window onkeydown={key} />

{#if app.failed}
  <div class="screen"><h1>ANVAYA</h1><p class="note bad">{app.failed}</p></div>
{:else if app.ready}
  <div class="shell">
    <nav aria-label="ANVAYA">
      <div class="brand"><img src="/static/brand/anvaya-seal-{app.settings.theme_mode === 'Ink-blue Black' ? 'dark' : 'light'}.svg" alt="" /><div><b>ANVAYA</b><span>অন্বয়</span></div></div>
      {#each groups as [name, items] (name)}
        <h2>{name}</h2>
        {#each items as [page, title, Icon] (page)}
          <button class:on={app.page === page} aria-current={app.page === page ? 'page' : undefined} onclick={() => go(page)}><Icon size={17} strokeWidth={1.7} />{title}</button>
        {/each}
      {/each}
    </nav>
    <main bind:this={main} class:fixed={app.page === 'reader' || app.page.startsWith('old:')}>
      {#if app.page.startsWith('old:')}
        {#key app.page + app.settings.language + app.settings.theme_mode}<OldPage name={app.page.slice(4)} />{/key}
      {:else}<Screen />{/if}
    </main>
  </div>
{/if}

<div class="toasts" aria-live="polite">
  {#each app.toasts as t (t.id)}
    <div class="toast" class:bad={t.bad} role={t.bad ? 'alert' : undefined}>
      <span class="grow">{t.text}</span>
      {#if t.undo}<button class="quiet" onclick={() => { dismiss(t.id); attempt(async () => t.undo!()); }}>{tr('Undo')}</button>{/if}
      <button class="quiet icon" onclick={() => dismiss(t.id)} aria-label={tr('Close')}><X size={15} /></button>
    </div>
  {/each}
</div>

<style>
  .shell { display: grid; grid-template-columns: 212px minmax(0, 1fr); height: 100%; }
  nav { background: var(--card); border-right: 1px solid var(--rule); padding: .9rem .6rem 1rem; overflow-y: auto; display: flex; flex-direction: column; gap: 1px; }
  .brand { display: flex; gap: .6rem; align-items: center; padding: 0 .5rem .5rem; line-height: 1.2; }
  .brand img { width: 34px; }
  .brand b { display: block; font: 600 1rem 'Source Serif 4', serif; letter-spacing: .14em; }
  .brand span { font-family: 'Tiro Bangla', serif; }
  nav h2 { font: 500 .78rem Inter, 'Noto Serif Bengali', sans-serif; color: var(--muted); padding: .8rem .6rem .25rem; }
  nav button { border: 0; background: none; justify-content: flex-start; padding: .3rem .6rem; min-height: 1.95rem; gap: .6rem; text-align: left; }
  nav button:hover { background: var(--bg); }
  nav .on { background: var(--accent-soft); color: var(--accent-text); font-weight: 500; }
  main { overflow-y: auto; min-width: 0; }
  main.fixed { overflow: hidden; }
  .toasts { position: fixed; right: 1.2rem; bottom: 1.2rem; display: flex; flex-direction: column; gap: .5rem; z-index: 60; width: min(24rem, 90vw); }
  .toast { display: flex; align-items: center; gap: .5rem; background: var(--text); color: var(--bg); border-radius: 7px; padding: .5rem .5rem .5rem .9rem; box-shadow: 0 6px 24px #0004; }
  .toast button { color: inherit; }
  .toast button.quiet:not(.icon) { text-decoration: underline; }
  .toast.bad { background: var(--danger-soft); color: var(--danger); border: 1px solid var(--danger); }
</style>
