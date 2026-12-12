# Ports Monitor (`ports_monitor`)

Part of the **System** app (`Ports` tab). Shows what is listening on your machine right now so you can spot port conflicts in seconds.

## How to Use It
- **Filter by Type:** Switch between `All`, `Dev`, `Odoo` (`8069`/`8072`/`odoo-bin`), and `DB` (`5432`/`5433`/`6379`) or search by port, process name, or command.
- **Inspect Full Command:** Long commands stay on one clean line in the table — click any process/command to open the slide-over drawer with the full command line, PID, bind address, and uptime.
- **Stop Stuck Processes:** Click **Kill** (or **Kill / Force Kill** inside the drawer) to stop your own dev processes safely. Protected system/root processes and this console's own PID cannot be killed.
