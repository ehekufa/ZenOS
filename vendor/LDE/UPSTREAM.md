# Vendored LDE source

This directory contains the upstream `ehekufa/LDE` source tree at commit
`20703e64167c3aa3d40cf9aa08f9df207fa83e4e` (MIT; see `LICENSE`). The source
is vendored so the ZenOS ISO builder can install the real LDE shell without a
network clone during image generation.

ZenOS-specific adaptations are intentionally small:

- `lde/cli.py` checks the required `wlr-layer-shell` protocol in `--doctor`;
- `lde/system/apps.py` only advertises the ZenOS installer when its executable
  is present, so an installed system does not show a broken live-only action.

The package contents and most of the implementation remain upstream LDE. See
`tools/alpine/vendor/README.md` for the additional generated Wayland protocol.
