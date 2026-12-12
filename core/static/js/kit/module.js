/** Module lifecycle wrapper eliminating mountedRoot/mountedShell/onEvent/unmount boilerplate. */

export function defineModule({ id, load, render, onTabChange = null, onEvent = null, unmount = null }) {
  let ctx = null;

  return {
    async mount(root, shell, initialTab) {
      ctx = { root, shell, tab: initialTab, data: null };
      ctx.data = await load(ctx);
      await render(ctx);
    },
    async onTabChange(tabId, shell) {
      if (!ctx) return;
      ctx.tab = tabId;
      ctx.shell = shell;
      if (onTabChange) await onTabChange(ctx);
      else await render(ctx);
    },
    async onEvent(evt) {
      if (!ctx || !ctx.shell.isActive()) return;
      if (evt?.module && id && evt.module !== id) return;
      if (onEvent) {
        await onEvent(ctx, evt);
      } else {
        ctx.data = await load(ctx);
        await render(ctx);
      }
    },
    unmount() {
      unmount?.(ctx);
      ctx = null;
    },
  };
}
