<script lang="ts">
  import { bringDatabase, call } from '../lib/api';
  import { app, attempt, go, loadEntities, loadLibrary, num, saveSettings, say, themeNames, tr } from '../lib/app.svelte';
  let file = $state<File | null>(null);
  let sure = $state(false);
  let busy = $state(false);
  async function bring() {
    busy = true;
    const r = await attempt(() => bringDatabase(file!));
    busy = false;
    if (!r) return;
    file = null; sure = false;
    await Promise.all([loadLibrary(), loadEntities()]);
    say(tr('{count} texts were brought in. What was here before is kept in {name}.', { count: r.documents, name: r.backup }));
    go('library');
  }
  async function backup() { const n = await attempt(() => call('backup')); if (n) say(tr('Backup made: {name}', { name: n })); }
</script>

<div class="screen">
  <h1>{tr('Settings')}</h1>
  <section class="card stack">
    <h2>{tr('Appearance')}</h2>
    <div class="line"><span class="what">{tr('Language')}</span>
      {#each [['en', 'English'], ['bn', 'বাংলা']] as [k, name] (k)}<label class="check"><input type="radio" name="lang" checked={app.settings.language === k} onchange={() => saveSettings({ language: k })} />{name}</label>{/each}</div>
    <div class="line"><span class="what">{tr('Theme')}</span>
      {#each themeNames() as n, i (n)}<label class="check"><input type="radio" name="theme" checked={app.settings.theme_mode === n} onchange={() => saveSettings({ theme_mode: n })} />{i === 0 ? tr('Light') : tr('Dark')}</label>{/each}</div>
  </section>
  <section class="card stack">
    <h2>{tr('Your data')}</h2>
    <p>{tr('Everything is kept in one folder on this computer:')}<br /><code>{app.folder}</code></p>
    <div class="line"><button onclick={() => attempt(() => call('open_folder'))}>{tr('Open the folder')}</button><button onclick={backup}>{tr('Make a backup now')}</button></div>
  </section>
  <section class="card stack">
    <h2>{tr('Bring in an earlier ANVAYA database')}</h2>
    <p class="muted">{tr('Choose the file textencode.db of an earlier version. It is copied, never changed. The copy replaces what is in this app now, and that is backed up first.')}</p>
    <input type="file" accept=".db" aria-label="textencode.db" onchange={(e) => { file = e.currentTarget.files?.[0] ?? null; sure = false; }} />
    {#if file}
      {#if app.documents.length}<label class="check"><input type="checkbox" bind:checked={sure} />{tr('Replace the {count} text(s) that are here now', { count: app.documents.length })}</label>{/if}
      <div><button class="main" disabled={busy || (app.documents.length > 0 && !sure)} onclick={bring}>{busy ? tr('Copying…') : tr('Bring it in')}</button></div>
    {/if}
    <p class="muted">{tr('Pictures and map images are not in that file. Copy the folder anvaya_media beside it into the folder above.')}</p>
  </section>
  <p class="line"><button class="quiet" onclick={() => go('old:render_settings')}>{tr('More settings (map sources, reading)')}</button><button class="quiet" onclick={() => go('old:render_help')}>{tr('Help and About')}</button><span class="muted">ANVAYA {num(app.version)}</span></p>
</div>

<style>.what { min-width: 6rem; color: var(--muted); } code { font-size: .92em; user-select: all; overflow-wrap: anywhere; } input[type='file'] { max-width: 100%; }</style>
