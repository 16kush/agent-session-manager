/** Confirm + busy-button + toast-on-error action helper. */

import { withBusyButton } from "../utils.js";

export async function confirmAndRun(shell, { title = "", message = "", confirmLabel = "Confirm", button = null, busyLabel = "Working...", run, ok = null, fail = null, after = null }) {
  if (title || message) {
    const confirmed = await shell.askConfirm(title, message, confirmLabel);
    if (!confirmed) return false;
  }
  const exec = async () => {
    try {
      const res = await run();
      const okMsg = typeof ok === "function" ? ok(res) : ok;
      if (okMsg) shell.showToast(okMsg);
      if (after) await after(res);
      return true;
    } catch (err) {
      const failMsg = typeof fail === "function" ? fail(err) : fail || `Error: ${err.message || "Action failed"}`;
      shell.showToast(failMsg);
      return false;
    }
  };
  return button ? withBusyButton(button, busyLabel, exec) : exec();
}
