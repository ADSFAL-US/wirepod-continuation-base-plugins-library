<script lang="ts">
  import { api, type MethodInfo } from '../lib/api';

  interface Props {
    pluginName: string;
    method: MethodInfo;
  }

  let { pluginName, method }: Props = $props();

  let payload = $state('{}');
  let running = $state(false);
  let result = $state<{ ok: boolean; text: string } | null>(null);

  let acceptsBody = $derived(!['GET', 'DELETE'].includes(method.http_method));

  async function invoke() {
    running = true;
    result = null;
    try {
      let parsed: Record<string, unknown> = {};
      if (acceptsBody && payload.trim()) {
        parsed = JSON.parse(payload) as Record<string, unknown>;
      }
      const response = await api.callMethod(pluginName, method.id, parsed);
      result = {
        ok: response.status_code < 400,
        text: `HTTP ${response.status_code}\n${JSON.stringify(response.body, null, 2)}`,
      };
    } catch (cause) {
      result = {
        ok: false,
        text: cause instanceof Error ? cause.message : String(cause),
      };
    } finally {
      running = false;
    }
  }
</script>

<div class="method">
  <div class="method-head">
    <span class="method-verb">{method.http_method}</span>
    <code class="method-path">{method.path}</code>
    <span class="muted">{method.id}</span>
  </div>
  {#if method.description}
    <p class="muted" style="margin: 0;">{method.description}</p>
  {/if}
  <div class="method-body">
    {#if acceptsBody}
      <textarea bind:value={payload} spellcheck="false" aria-label="JSON payload"></textarea>
    {/if}
    <div>
      <button type="button" class="btn" disabled={running} onclick={invoke}>
        {running ? 'Выполняется…' : 'Вызвать'}
      </button>
    </div>
    {#if result}
      <pre class="method-result {result.ok ? '' : 'bad'}">{result.text}</pre>
    {/if}
  </div>
</div>
