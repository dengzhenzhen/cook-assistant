// Validate compiled output: Node's core modules are unavailable in WeChat.
import assert from 'node:assert/strict'
import { readFileSync, readdirSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { builtinModules } from 'node:module'
import { checkWxmlAttributes } from './wxml-checks.mjs'
const builtins = new Set(builtinModules.flatMap(name => [name, `node:${name}`]))
function check(directory) {
  for (const entry of readdirSync(directory, { withFileTypes: true })) {
    const path = join(directory, entry.name)
    if (entry.isDirectory()) check(path)
    else if (entry.name.endsWith('.wxml')) {
      checkWxmlAttributes(readFileSync(path, 'utf8'), path)
    } else if (entry.name.endsWith('.js')) {
      const source = readFileSync(path, 'utf8')
      for (const match of source.matchAll(/\brequire\s*\(\s*['"]([^'"]+)['"]\s*\)/g)) {
        assert.ok(!builtins.has(match[1]), `${path} requires Node module ${match[1]}`)
      }
    }
  }
}
const root = 'dist/build/mp-weixin'
const manifest = JSON.parse(readFileSync(join(root, 'app.json'), 'utf8'))
const checked = new Set()
function verifyComponent(name) {
  if (checked.has(name)) return
  checked.add(name)
  for (const ext of ['wxml', 'js', 'json']) {
    const file = join(root, name + '.' + ext)
    assert.ok(readFileSync(file, 'utf8').trim(), 'Empty page or component file: ' + file)
  }
  const config = JSON.parse(readFileSync(join(root, name + '.json'), 'utf8'))
  for (const path of Object.values(config.usingComponents || {})) {
    if (path.startsWith('plugin://')) continue
    verifyComponent(path.startsWith('/') ? path.slice(1) : join(dirname(name), path))
  }
}
for (const page of manifest.pages) verifyComponent(page)
const assets = readdirSync('src/static/art').filter(name => name.endsWith('.png')).map(name => 'static/art/' + name)
for (const tab of manifest.tabBar.list) assets.push(tab.iconPath, tab.selectedIconPath)
for (const file of assets) {
  const source = readFileSync(join('src', file))
  assert.ok(source.length && source.equals(readFileSync(join(root, file))), 'Missing or stale asset: ' + file)
}
console.log('Verified page files for ' + manifest.pages.length + ' registered pages.')
console.log('Verified ' + (checked.size - manifest.pages.length) + ' components and ' + assets.length + ' bundled images.')
check(root)
const client = readFileSync('dist/build/mp-weixin/lib/client.js', 'utf8')
assert.ok(!client.includes('import.meta'), 'Unresolved import.meta in mini-program client')
if (process.env.VITE_API_BASE_URL) {
  assert.ok(client.includes(JSON.stringify(process.env.VITE_API_BASE_URL)), 'Backend URL was not injected')
}
console.log('Mini-program output: WXML attribute newlines checked; no Node core imports; backend configuration checked.')
