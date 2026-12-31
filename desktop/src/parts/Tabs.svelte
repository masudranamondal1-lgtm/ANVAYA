<script lang="ts" generics="K extends string">
  let { tabs, active = $bindable() }: { tabs: [K, string][]; active: K } = $props();
  function key(e: KeyboardEvent) {
    const i = tabs.findIndex(([k]) => k === active);
    const n = e.key === 'ArrowRight' ? i + 1 : e.key === 'ArrowLeft' ? i - 1 : -9;
    if (n < -1) return;
    active = tabs[(n + tabs.length) % tabs.length][0];
    const list = (e.currentTarget as HTMLElement).children;
    (list[(n + tabs.length) % tabs.length] as HTMLElement).focus();
  }
</script>

<div class="tabs" role="tablist" tabindex="-1" onkeydown={key}>
  {#each tabs as [k, name] (k)}
    <button role="tab" aria-selected={active === k} tabindex={active === k ? 0 : -1} onclick={() => (active = k)}>{name}</button>
  {/each}
</div>
