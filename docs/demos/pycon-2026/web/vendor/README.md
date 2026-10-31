# Vendored three.js

The PyCon demo page renders its 3D repository graph with three.js. The library is
vendored so the page works fully offline and makes no CDN request.

- Source: npm package `three@0.187.0` (official tarball, `npm pack three@0.187.0`)
- License: MIT (`three.LICENSE`, copied verbatim from the package)
- Purpose: WebGL scene for the repository graph chapter; no loaders, workers or network access are used by the page
- Not added to `package.json`: the files below are committed as-is

## Files and SHA-256

| File | SHA-256 |
|---|---|
| `three.module.js` | `104f56145899722094556490d787aae0617cc2fc3382f31df02d724ea1aee341` |
| `three.core.js` | `613e370f76638fdef83926642bf256dc9615684922de1ce1f63a8583e5d78578` |
| `three.LICENSE` | `8b378ebe60e2fe500158cb0ac71cb5e8b7d92953c2abcc63a0eb90499653b5bc` |

Tarball SHA-1 as reported by npm: `face29ee2de9bcc31a1b573a76f224e35e0b2894`.

## Why these files and not a `.min.js`

The 0.187.0 package ships no `three.module.min.js`; its `build/` directory holds the
unminified ES modules `three.module.js` and `three.core.js` (the `exports` map points
`import` at `build/three.module.js`). Both are vendored under their real names rather
than renaming an unminified file to `.min.js`. `three.module.js` imports its sibling
`./three.core.js`, so both files must be served from the same directory.

The page server serves these routes from a fixed allowlist:

- `/web/vendor/three.module.js`
- `/web/vendor/three.core.js`

The bundled code contains `fetch`/`XMLHttpRequest` only inside `FileLoader`, which the
page never calls; URLs that appear in the sources are comments and XML namespaces.

## How to verify

```sh
D=$(mktemp -d) && (cd "$D" && npm pack three@0.187.0 && tar xzf three-0.187.0.tgz)
shasum -a 256 "$D/package/build/three.module.js" "$D/package/build/three.core.js" "$D/package/LICENSE"
shasum -a 256 docs/demos/pycon-2026/web/vendor/three.module.js docs/demos/pycon-2026/web/vendor/three.core.js docs/demos/pycon-2026/web/vendor/three.LICENSE
```

The two sets of hashes must match the table above.
