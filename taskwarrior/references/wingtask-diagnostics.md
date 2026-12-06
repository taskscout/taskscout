# WingTask diagnostics

**WingTask troubleshooting:** Use the WingTask API only for read-only diagnostics when helping the user troubleshoot WingTask, including comparing what WingTask returns with synced CLI data. Check the [API schema](https://app.wingtask.com/api/docs/openapi.json) to confirm that an endpoint is read-only. Make requests with `../scripts/request.py`, which reads the token from macOS Keychain. Keep the token out of logs, files, and chat.
