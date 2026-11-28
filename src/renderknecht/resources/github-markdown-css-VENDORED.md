# Vendored github-markdown-css

This directory carries a vendored copy of
[github-markdown-css](https://github.com/sindresorhus/github-markdown-css)
by Sindre Sorhus, used to style the HTML export (`renderknecht --format html`).

The files are kept unchanged. When you bump the version, replace all three
stylesheets and the license file from the same tag, and update the SHA-256
sums below.

- Upstream version: **v5.9.0** (tag `v5.9.0`, release 2026-02-03)
- License: MIT (`LICENSE-github-markdown-css`, upstream file `license`)

| File | Source URL | SHA-256 |
|---|---|---|
| `github-markdown.css` | `https://raw.githubusercontent.com/sindresorhus/github-markdown-css/v5.9.0/github-markdown.css` | `6112686f954db5d3806fb96116d2ab20ad3018469ab1015c587fd8efe7d25cf4` |
| `github-markdown-light.css` | `https://raw.githubusercontent.com/sindresorhus/github-markdown-css/v5.9.0/github-markdown-light.css` | `de2d14b5290b8cf2af74c95e92560d9c00642ae72de0b856cece3e4eddb2d885` |
| `github-markdown-dark.css` | `https://raw.githubusercontent.com/sindresorhus/github-markdown-css/v5.9.0/github-markdown-dark.css` | `b45ead2db01f5856c4eb378f21f47da63f6b0ecf3be5d06385472164b7283df6` |

The combined `github-markdown.css` switches between light and dark through
`@media (prefers-color-scheme)`. The separate light and dark variants exist
because the combined file cannot force a theme against the operating system
preference: its `.markdown-body` selector always matches inside the media
query. Documents pick a variant with the `theme` front-matter key (`light`,
`dark`, or `system`, default `system`).

The `syntax-light.css` and `syntax-dark.css` files in this directory are not
vendored files. They copy the code colors from the `.pl-*` rules of the vendored
files, so you must update them when you bump github-markdown-css.
