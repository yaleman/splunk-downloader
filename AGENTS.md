# Development expectations

- The default HTTP User-Agent must identify the application and installed package
  version (`splunk-downloader/<version>`). Preserve the documented CLI and
  environment-variable override.
- Fetch both official Splunk release listings independently. Treat 403, 404,
  timeouts and other request exceptions as warning diagnostics on stderr;
  never discard results from a successful listing or emit a Python traceback
  for a request failure.
- If either official listing fails, emit available matching URLs on stdout but
  exit 1, unless the user explicitly enabled LiveHybrid and that listing was
  successfully fetched. If the explicitly enabled alternative also fails, exit
  1. If every source fails, report a clear CLI error and exit 1. Installer
  download request failures must also be handled and return a nonzero exit.
- Tests must use temporary paths for filesystem writes, caches and subprocess
  working directories, and mock network requests. Run `mise check` before
  considering code changes complete.
- LiveHybrid parsing must enforce the supported four- or five-column TSV
  layout, product, version, build and package path. Ignore the optional
  verification metadata. A malformed feed must not count as a successful
  fallback or silently omit releases. Regression tests must cover schema drift.
