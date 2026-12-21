# Report fonts

Noto Sans (Latin, Greek, Cyrillic) and Noto Sans Bengali, from
https://github.com/notofonts/notofonts.github.io (`fonts/*/hinted/ttf/`),
licensed under the SIL Open Font License 1.1 (`OFL-*.txt`). Noto has no
Reserved Font Name, so the subsets keep their names.

To keep the repository small they are subset without hinting:

```sh
pyftsubset NotoSans-Regular.ttf --layout-features='*' --no-hinting \
  --unicodes="U+0000-024F,U+0250-02FF,U+0300-036F,U+0370-03FF,U+0400-052F,U+1E00-1EFF,U+2000-206F,U+20A0-20CF,U+2100-214F,U+2190-21FF,U+2200-22FF,U+25A0-25FF,U+FEFF,U+FFFD"
pyftsubset NotoSansBengali-Regular.ttf --unicodes="*" --layout-features='*' --no-hinting
```

(the same for the Bold files). Greek and Cyrillic stay in so that look-alike
domains show the letters they really contain.
