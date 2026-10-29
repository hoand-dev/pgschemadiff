import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const themes = [
  ['app', new URL('./src/theme.css', import.meta.url)],
  ['design reference', new URL('../../../../docs/ui-design/reference/theme.css', import.meta.url)],
];

test('Latte canvas is white in app and design reference', () => {
  for (const [name, url] of themes) {
    const css = readFileSync(url, 'utf8');
    assert.match(css, /:root\[data-theme="latte"\]\s*\{[^}]*--base:\s*#fff\s*;/s, `${name} base`);
    assert.match(css, /:root\[data-theme="latte"\]\s+body\s*\{\s*background:\s*#fff;\s*\}/, `${name} body background`);
  }
});
