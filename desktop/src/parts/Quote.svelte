<script lang="ts">
  let { hit, small = false }: { hit: { left: string; match: string; right: string }; small?: boolean } = $props();
</script>

<span class="bn" class:small lang="bn">{hit.left}<mark>{hit.match}</mark>{hit.right}</span>

<style>.small { font-size: .97em; }</style>
