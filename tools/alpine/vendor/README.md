# Bundled Wayland protocol source

`wlr-layer-shell-unstable-v1.xml` is the public layer-shell protocol XML from
`https://github.com/swaywm/wlroots`, mirror commit
`0855cdacb2eeeff35849e2e9c4db0aa996d78d10`. The mirror records the project's
move to freedesktop.org; the layer-shell protocol remains version 4, matching
Alpine 3.25's wlroots 0.20 / Sway stack. The XML carries its upstream
permissive copyright and license notice.

Alpine's `py3-wayland` package provides PyWayland and the core Wayland
protocols, but not wlroots' layer-shell protocol. During ISO generation the
Alpine PyWayland scanner combines this XML with the system `wayland.xml` and
stable `xdg-shell.xml`; the layer-shell protocol references both `wl_surface`
and `xdg_popup`. The overlay adds the generated `wlr_layer_shell_unstable_v1`
and `xdg_shell` Python modules without replacing PyWayland's packaged core
bindings. The installer preserves both generated modules together with LDE,
so the installed Sway session uses the same protocols.
