<script>
  import { magicLinkIconPaths } from "../../magicLinkIcon.js";
</script>

<svg
  xmlns="http://www.w3.org/2000/svg"
  width="14"
  height="14"
  viewBox="0 0 24 24"
  fill="none"
  stroke="currentColor"
  stroke-width="1.8"
  stroke-linecap="round"
  stroke-linejoin="round"
  aria-hidden="true"
>
  {#each magicLinkIconPaths as path}
    <path d={path} />
  {/each}
</svg>
