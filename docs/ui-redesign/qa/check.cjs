const { chromium } = require('playwright')
const fs = require('fs'),
  path = require('path'),
  assert = require('node:assert/strict')
const version = process.argv[2] || 'new',
  scope = process.argv[3] || 'pages'
assert.ok(['old', 'new'].includes(version))
assert.ok(['pages', 'journey', 'controls'].includes(scope))
const root = path.resolve(process.env.UNI_ROOT || 'frontend/uniapp')
const base = root + '/dist/build/h5',
  out = path.resolve(process.env.QA_OUTPUT || __dirname)
fs.mkdirSync(out, { recursive: true })
if (process.env.QA_METRICS) fs.mkdirSync(process.env.QA_METRICS, { recursive: true })
const fonts = path.dirname(require.resolve('@fontsource/noto-sans-sc/400.css'))
const css =
  fs.readFileSync(fonts + '/400.css', 'utf8').replaceAll('Noto Sans SC', 'PingFang SC') +
  ' body,uni-page-head,.uni-page-head__title,.uni-tabbar__label,input,textarea,.uni-input-placeholder,.uni-textarea-placeholder {font-family:"PingFang SC",sans-serif!important}'
const plan = require(root + '/src/lib/sample-meal.json')
plan.origin = '2026-12-29T10:30:00.000Z'
const recipes = Object.entries(plan.recipes).map(([id, name]) => ({
  name,
  recipe_id: id,
  servings: 2,
  ingredients: plan.recipe_snapshots[id].ingredients,
  confirmed: true,
  tasks: plan.request.tasks.filter((t) => t.recipe_id === id),
  holds: plan.request.holds.filter((h) => h.start_task[0] === id),
  continuous_groups: plan.request.continuous_groups.filter((g) => g.task_ids[0][0] === id),
}))
const states = {}
for (const r of plan.plan.tasks)
  if (r.start_seconds <= 660)
    states[r.task_id] = {
      started: r.start_seconds,
      status: r.end_seconds <= 660 ? 'completed' : 'running',
      ...(r.end_seconds <= 660 ? { ended: r.end_seconds } : {}),
    }
if (version === 'new') {
  const mp = root + '/dist/build/mp-weixin'
  const app = JSON.parse(fs.readFileSync(mp + '/app.json', 'utf8'))
  assert.equal(app.pages.length, 12)
  for (const [page, labels] of Object.entries({
    login: ['看看两菜一汤怎么做'],
    timeline: ['开始体验', '快速演示', '跟着做饭 · 真实计时'],
    guest: ['真实时间', '24 倍速'],
  })) {
    assert.ok(app.pages.includes('pages/' + page))
    const wxml = fs.readFileSync(mp + '/pages/' + page + '.wxml', 'utf8')
    for (const label of labels) assert.ok(wxml.includes(label), page + ': ' + label)
  }
}
const kitchen = { kitchen_id: 'my', cook_count: 1, capacities: plan.request.capacities }

// Use only local fixtures. No user credentials or real API requests are needed.
function mockResponse(file, body, session) {
  if (file.endsWith('/recipes')) return recipes
  if (file.endsWith('/default')) return kitchen
  if (file.endsWith('/my')) return body
  if (file.includes('/sessions/')) return { version: 1, document: session }
  if (file.endsWith('/recalculate')) return plan.plan
  if (file.endsWith('/from-recipes')) return plan
  if (file.endsWith('/recommendations/menu')) {
    return {
      dishes: recipes.map((r) => ({
        name: r.name,
        matched_recipe_id: r.recipe_id,
        reason: '搭配家常菜',
        estimated_minutes: 12,
        effort: 'medium',
      })),
      warnings: [],
    }
  }
  if (file.endsWith('/auth/login')) return { user_id: 'demo', access_token: 'fixture' }
  if (file.endsWith('/profile')) return { name: '小满' }
  if (file.endsWith('/ai/status')) return { configured: true, daily_used: 2, daily_limit: 10 }
  if (file.endsWith('/import/text')) return { job_id: 'draft', status: 'pending' }
  if (file.endsWith('/import-jobs/draft'))
    return { status: 'completed', recipe: { ...recipes[1], confirmed: false } }
  if (file.endsWith('/sync/edit')) return { document: body.document }
  if (file.endsWith('/scale')) return plan.recipe_snapshots[file.split('/').at(-2)]
  if (file.endsWith('/recipes/t')) return recipes[1]
  return {}
}

;(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH })
  try {
    await Promise.all(
      [
        [375, 812],
        [320, 568],
        [390, 844],
      ].map(async ([width, height]) => {
        const p = await browser.newPage({
          viewport: { width, height },
          locale: 'zh-CN',
          timezoneId: 'Asia/Shanghai',
        })
        const errors = [],
          requests = [],
          metrics = {}
        p.on('pageerror', (e) => {
          errors.push(e.message)
          console.log('error', width, e.message)
        })
        p.setDefaultTimeout(4000)
        const session = {
          id: 'check',
          origin: new Date(Date.now() - 660000).toISOString(),
          snapshot: plan,
          states,
          started_at: new Date(Date.now() - 660000).toISOString(),
          paused: false,
          auto_seconds: 60,
        }
        await p.route('**/*', (route) => {
          const req = route.request(),
            file = new URL(req.url()).pathname
          if (file.startsWith('/api/')) {
            const body = req.postDataJSON()
            requests.push({ file, body })
            const result = mockResponse(file, body, session)
            return route.fulfill({ json: result })
          }
          const target = file.startsWith('/files/')
            ? fonts + file
            : base + (file === '/' ? '/index.html' : file)
          if (!fs.existsSync(target)) {
            if (file.startsWith('/static/') && file.endsWith('.png')) errors.push('missing ' + file)
            return route.abort()
          }
          return route.fulfill({ path: target })
        })
        const wait = (n) => p.waitForTimeout(n)
        const get = (label) =>
          p
            .getByText(label, { exact: typeof label === 'string' })
            .filter({ visible: true })
            .first()
        const click = async (label) => {
          await get(label).click()
          await wait(350)
        }
        const read = (key) =>
          p.evaluate((k) => JSON.parse(localStorage.getItem('kaifan:uniapp:' + k) || 'null')?.data, key)
        const open = async (name) => {
          await p.goto('http://localhost:8080/?visit=' + name.split('?')[0] + '#/pages/' + name)
          await wait(450)
        }
        const hold = async (index) => {
          const e = p.locator('.hold-button:visible').nth(index)
          await e.scrollIntoViewIfNeeded()
          const b = await e.boundingBox()
          await p.mouse.move(b.x + b.width / 2, b.y + b.height / 2)
          await p.mouse.down()
          await wait(1400)
          await p.mouse.up()
          await wait(320)
        }
        async function snap(name) {
          await wait(200)
          await p.addStyleTag({ content: css })
          await p.evaluate(() => document.fonts.ready)
          // Measure the active page, then return it to the top for the comparison screenshot.
          const result = await p.evaluate(() => {
            const page = [...document.querySelectorAll('uni-page')]
              .filter((x) => x.getBoundingClientRect().height)
              .pop()
            const rect = (e) => {
              const b = e.getBoundingClientRect()
              return [
                e.innerText?.trim().slice(0, 22) || e.tagName,
                ...[b.x, b.y, b.width, b.height].map(Math.round),
              ]
            }
            const elements = [
              ...page.querySelectorAll(
                'uni-page-body uni-button,uni-page-body uni-input,uni-page-body uni-textarea,uni-page-body uni-text,uni-page-body uni-view',
              ),
            ].filter((e) => e.getBoundingClientRect().width)
            const overflow = elements
              .filter((e) => {
                const b = e.getBoundingClientRect()
                return b.left < -1 || b.right > innerWidth + 1
              })
              .map(rect)
            const controls = elements.filter((e) =>
              e.matches('uni-button,uni-input,uni-textarea,.counter uni-text,.chip'),
            )
            const blocks = []
            const result = {
              w: document.documentElement.scrollWidth,
              h: document.documentElement.scrollHeight,
              overflow,
              controls: controls.map(rect),
              blocked: blocks,
            }
            for (const e of controls) {
              if (e.matches('[disabled],.disabled')) continue
              e.scrollIntoView({ block: 'center', behavior: 'instant' })
              const b = e.getBoundingClientRect(),
                target = document.elementFromPoint(b.x + b.width / 2, b.y + b.height / 2)
              if (!target || (!e.contains(target) && !target.contains(e)))
                blocks.push([rect(e), target?.className])
            }
            window.scrollTo({ top: document.documentElement.scrollHeight, behavior: 'instant' })
            const last = [...elements]
              .reverse()
              .find(
                (e) =>
                  e.matches('uni-text,uni-button,uni-input,uni-textarea') &&
                  !e.closest('.dock,.start,.shade') &&
                  e.getBoundingClientRect().height > 0,
              )
            const bottom = [...document.querySelectorAll('.dock,.uni-tabbar,.start')]
              .filter(
                (e) => e.getBoundingClientRect().height && getComputedStyle(e).position === 'fixed',
              )
              .map((e) => e.getBoundingClientRect().top)
            if (last) {
              const b = last.getBoundingClientRect()
              result.last = rect(last)
              result.gap = Math.round(Math.min(innerHeight, ...bottom) - b.bottom)
            }
            window.scrollTo({ top: 0, behavior: 'instant' })
            return result
          })
          metrics[name] = result
          if (result.w > width || result.overflow.length || result.blocked.length || result.gap < -1)
            errors.push(
              name +
                ' layout ' +
                JSON.stringify([
                  result.w,
                  result.gap,
                  result.last,
                  result.overflow.slice(0, 2),
                  result.blocked.slice(0, 2),
                ]),
            )
          if (result.w > width || result.overflow.length || result.blocked.length)
            console.log(
              width,
              name,
              'width',
              result.w,
              'overflow',
              result.overflow.slice(0, 2),
              'blocked',
              result.blocked.slice(0, 4),
            )
          if (
            width === 375 ||
            name === 'execute' ||
            name === 'guest' ||
            (version === 'new' && name === 'plan')
          )
            await p.screenshot({ path: out + '/' + version + '-' + width + '-' + name + '.png' })
        }
        const clickControl = async (e) => {
          await e.scrollIntoViewIfNeeded()
          await e.click()
          await wait(500)
        }
        const button = (label) => p.locator('uni-button:visible').filter({ hasText: label }).first()
        const text = () => p.locator('body').innerText()
        const acct = async () => (await read('demo:active_session'))?.document
        async function extra(name) {
          if (version === 'new' && ['guest', 'execute'].includes(name)) {
            const sizes = await p
              .locator('.hold-button:visible,.pause:visible,.extend:visible')
              .evaluateAll((buttons) =>
                buttons.map((el) => [el.innerText, el.getBoundingClientRect().height]),
              )
            assert.equal(sizes.length, name === 'execute' ? 5 : 2)
            for (const [label, height] of sizes) assert.ok(height >= 44, label + ' is ' + height + 'px')
          }
          if (name === 'login') {
            const input = p.locator('input:visible')
            await input.first().fill('ui-test@example.test')
            await input.last().fill('fixture-pass')
            assert.equal(await input.first().inputValue(), 'ui-test@example.test')
          }
          if (name === 'timeline') {
            await click(/本餐食材清单|备料清单|食材清单/)
            await click(/待准备/)
            assert.equal((await read('global:guest:prepared')).length, 1)
            await snap('ingredients')
            await click(/本餐食材清单|备料清单|食材清单/)
          }
          if (name === 'guest') {
            await hold(0)
            assert.equal((await read('global:guest:session')).states.s0.status, 'completed')
            if (version === 'old') await click('暂停安排新步骤')
            else await clickControl(button(/暂停(安排)?新步骤/))
            assert.ok((await read('global:guest:session')).paused)
            if (version === 'old') await click('恢复安排新步骤')
            else await clickControl(button(/恢复安排新步骤/))
            assert.equal((await read('global:guest:session')).paused, false)
          }
          if (name === 'execute') {
            if (version === 'new') {
              await click(/查看全部待做步骤/)
              assert.ok(await get(/收起后续步骤/).isVisible())
              await click(/收起后续步骤/)
            }
            await clickControl(button(/\+1 分钟|加 1 分钟/))
            assert.equal((await acct()).states.s2.extra_seconds, 60)
            const first = await p.locator('.hold-button:visible').count()
            assert.equal(first, 2)
            await hold(0)
            const after = (await acct()).states
            const remaining = after.s2.status === 'running' ? 's2' : 'g0'
            assert.equal(Object.values(after).filter((s) => s.status === 'completed').length, 5)
            const card = p
              .locator('uni-view.timer-panel:visible,uni-view.work:visible,uni-view.card:visible')
              .filter({ hasText: remaining === 's2' ? '小火炖至冬瓜透明' : '小白菜洗净沥干' })
              .filter({ has: p.locator('.hold-button') })
              .first()
            const action = card.locator('.hold-button').first()
            await action.scrollIntoViewIfNeeded()
            const b = await action.boundingBox()
            await p.mouse.move(b.x + b.width / 2, b.y + b.height / 2)
            await p.mouse.down()
            await wait(1400)
            await p.mouse.up()
            await wait(420)
            const final = (await acct()).states
            assert.equal(final.s2.status, 'completed')
            assert.equal(final.g0.status, 'completed')
          }
          if (name === 'discover') {
            await clickControl(button(/推荐一桌菜/))
            assert.equal((await read('demo:menu_draft')).dishes.length, 2)
            await snap('recommended')
            if (version === 'new') {
              assert.equal(await p.locator('.options:visible').count(), 0)
              await click(/调整条件/)
              await click('＋')
              await click(/收起条件/)
              assert.equal(await p.locator('.options:visible').count(), 0)
              assert.equal((await read('demo:menu_draft')).settings.servings, 3)
              assert.equal((await read('demo:menu_draft')).dishes.length, 2)
            }
          }
          if (name === 'kitchen') {
            await click('＋')
            await clickControl(button(/保存厨房/))
            assert.equal(requests.findLast((r) => r.file.endsWith('/kitchens/my')).body.cook_count, 2)
          }
          if (name === 'plan') {
            if (version === 'new') {
              await click('＋')
              assert.deepEqual(Object.values(await read('demo:meal_servings')), [3, 3, 3])
              await click('−')
            }
            const input = p.locator('input:visible').first()
            await input.fill('3')
            await input.blur()
            assert.equal(Object.values(await read('demo:meal_servings'))[0], 3)
            await clickControl(button(/生成烹饪计划/))
            assert.match(p.url(), /timeline/)
          }
          if (name === 'import') {
            await clickControl(button(/解析文字菜谱/))
            assert.match(await text(), /请输入菜名/)
            await p.locator('textarea:visible').first().fill('番茄炒蛋')
            await clickControl(button(/解析文字菜谱/))
            assert.match(p.url(), /editor/)
          }
          if (name === 'editor') {
            const input = p.locator('input:visible').first()
            if (version === 'new') {
              await input.fill('')
              await input.blur()
              await clickControl(button(/确认内容并保存/))
              assert.ok(await p.locator('#basics .error').isVisible())
              await input.fill('家常番茄炒蛋')
              await input.blur()
              const task = p.locator('#task-0 textarea').first()
              const original = await task.inputValue()
              await task.fill('')
              await task.blur()
              await clickControl(button(/确认内容并保存/))
              assert.ok(await p.locator('#task-0 .error').first().isVisible())
              const issue = await p.locator('#task-0 .error').first().boundingBox()
              assert.ok(issue.y > 20 && issue.y < height - 40)
              await task.fill(original)
              await task.blur()
            } else await input.fill('家常番茄炒蛋')
            await clickControl(button(/确认内容并保存/))
            assert.equal(
              requests.findLast((r) => r.file.endsWith('/sync/edit')).body.document.name,
              '家常番茄炒蛋',
            )
          }
          if (name === 'sample' && version === 'new') {
            await click('−')
            assert.equal(await p.locator('.count:visible').first().innerText(), '1')
            await click('＋')
            assert.equal(await p.locator('.count:visible').first().innerText(), '2')
          }
        }
        const checked = async (name) => {
          try {
            await extra(name)
          } catch (e) {
            console.error('FAIL', width, name, e.message.slice(0, 280))
            errors.push(name + ': ' + e.message.slice(0, 160))
          }
        }
        await p.addInitScript(() =>
          localStorage.setItem('kaifan:uniapp:global:server', 'http://localhost:8080'),
        )
        await p.goto('http://localhost:8080/')
        await wait(650)
        if (scope === 'controls') {
          // A second ready timer must remain reachable without expanding the queue.
          const pending = structuredClone(session)
          delete pending.states.s2
          delete pending.states.g0
          const timer = pending.snapshot.plan.tasks.find((row) => row.task_id === 's2')
          timer.start_seconds += 5
          timer.end_seconds += 5
          pending.origin = new Date(Date.now() - 670000).toISOString()
          await p.evaluate((document) => {
            const put = (k, data) =>
              localStorage.setItem('kaifan:uniapp:' + k, JSON.stringify({ type: 'object', data }))
            put('global:auth', { user_id: 'demo', access_token: 'fixture' })
            put('demo:active_session', { document, version: 1, mutation: null })
          }, pending)
          await open('execute')
          await snap('queue')
          assert.equal((await acct()).states.s2, undefined)
          assert.equal(await button(/开始并计时/).count(), 1, 'Ready timer absent in collapsed queue')
          await clickControl(button(/开始并计时/))
          await p.waitForFunction(
            () =>
              JSON.parse(localStorage.getItem('kaifan:uniapp:demo:active_session')).data.document.states
                .g0?.status === 'running',
          )
          assert.equal((await acct()).states.s2.status, 'running')
          assert.equal((await acct()).states.g0.status, 'running')
          assert.deepEqual(errors, [])
          console.log(width, 'ready timer started from collapsed queue')
          await p.close()
          return
        }
        if (scope === 'journey') {
          await checked('login')
          await clickControl(button(/^登录$/))
          await p.waitForTimeout(400)
          assert.equal((await read('global:auth')).user_id, 'demo')
          const search = p.locator('.search input').first()
          await search.fill('虾仁')
          await wait(180)
          assert.match(await text(), /没有找到匹配/)
          await search.fill('鸡蛋')
          await wait(160)
          assert.equal(await p.locator('.recipe:visible').count(), 1)
          await clickControl(button(/今晚做/))
          await search.fill('')
          await wait(150)
          await clickControl(button(/今晚做/))
          await clickControl(button(/今晚做/))
          assert.equal((await read('demo:selected_recipe_ids')).length, 3)
          await clickControl(button(/安排做饭/))
          await clickControl(button(/生成烹饪计划/))
          await p.waitForTimeout(400)
          assert.match(p.url(), /timeline/)
          await clickControl(button(/开始烹饪/))
          await wait(350)
          assert.match(p.url(), /execute/)
          assert.equal((await acct()).states.s0.status, 'running')
          await hold(0)
          assert.equal((await acct()).states.s0.status, 'completed')
          await clickControl(button(/暂停新步骤/))
          assert.ok((await acct()).paused)
          await clickControl(button(/恢复安排新步骤/))
          assert.equal((await acct()).paused, false)
          await p.evaluate(() => localStorage.clear())
          await open('recipes')
          await get(/看看两菜一汤怎么做/).waitFor()
          await click(/看看两菜一汤怎么做/)
          const last = p.locator('.steps .step').last()
          await last.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight))
          await wait(180)
          const b = await last.boundingBox(),
            dock = await p.locator('.dock').first().boundingBox()
          console.log(width, 'last step yMax', b.y + b.height, 'dock top', dock.y)
          assert.ok(b.y + b.height <= dock.y + 1)
          await click('开始体验')
          await clickControl(button(/快速演示/))
          await wait(300)
          assert.equal((await read('global:guest:session')).mode, 'demo')
          assert.match(await text(), /24 倍|24倍/)
          await clickControl(button(/保留进度并返回/))
          await wait(400)
          assert.ok((await read('global:guest:session')).paused)
          await clickControl(button(/继续快速演示/))
          assert.match(await text(), /已暂停/)
          console.log(width, 'journey done', errors)
          assert.deepEqual(errors, [])
          await p.close()
          return
        }
        await snap('login')
        await checked('login')
        await click(/看看两菜一汤怎么做/)
        await snap('timeline')
        await checked('timeline')
        await click('开始体验')
        await click(/跟着做饭/)
        await snap('guest')
        await checked('guest')
        await p.evaluate(
          ({ plan, session }) => {
            const put = (k, data) =>
              localStorage.setItem('kaifan:uniapp:' + k, JSON.stringify({ type: 'object', data }))
            put('global:auth', { user_id: 'demo', access_token: 'fixture' })
            put('demo:selected_recipe_ids', Object.keys(plan.recipes))
            put('demo:active_session', { document: session, version: 1, mutation: null })
            put('demo:latest_plan', plan)
            put('demo:last_completed_meal', {
              id: 'last',
              dishes: Object.entries(plan.recipes).map(([id, name]) => ({ id, name, servings: 2 })),
              feedback: '时间合适',
            })
            localStorage.removeItem('kaifan:uniapp:global:guest:session')
          },
          { plan, session },
        )
        for (const name of [
          'recipes',
          'plan',
          'execute',
          'discover',
          'kitchen',
          'mine',
          'import',
          'editor?id=t',
          'sample?template=dinner-v1',
        ]) {
          await open(name)
          await snap(name.split('?')[0])
          await checked(name.split('?')[0])
        }
        if (process.env.QA_METRICS)
          fs.writeFileSync(
            path.join(process.env.QA_METRICS, version + '-' + width + '.json'),
            JSON.stringify({ metrics, errors }, null, 2),
          )
        if (errors.length) process.exitCode = 1
        console.log('done', width, Object.keys(metrics).length, errors)
        await p.close()
      }),
    )
  } finally {
    await browser.close()
  }
})()
