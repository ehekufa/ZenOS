# ZenOS Linux website

A static EN/RU/ES landing page for the Alpine Linux x86_64 edition of ZenOS. English is the default; the selected language can be changed from the header and is saved in browser storage. It uses locally served fonts and artwork; no runtime framework or external service is required.

## Run locally

From the repository root:

```sh
python3 -m http.server 8000 --bind 0.0.0.0 --directory website
```

Then open `http://localhost:8000`.

## GitHub Pages and checks

The `Validate and deploy ZenOS Linux website` workflow checks JavaScript syntax and local asset references. It runs for website-related pushes and pull requests. To publish, set **Settings → Pages → Build and deployment → Source** to **GitHub Actions**. Successful pushes to `main` then publish `website/` to [https://ehekufa.github.io/C_OS/](https://ehekufa.github.io/C_OS/); a manual run on `main` is also supported.

The page describes the current Alpine Linux x86_64 target: Wayland/Sway, ZenOS Launcher, App Center, optional Alpine packages, and the CI ISO-size/boot checks. It does not claim that QEMU validates real Wi-Fi, Sway sessions, or physical GPU acceleration.
