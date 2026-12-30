# 12 页 H5 独立验收

[逐屏设计](../DESIGN.md) · [项目进度](../PROGRESS.md)

## 条件和对照

旧版从 `git archive c0d3913146c166fc530d5f9480dcde90b7d54842 frontend/uniapp` 解出。本次 Node.js 为 22.23.3，uni-app 编译器为 5.39。旧版与改版各用一个临时目录和独立 node_modules 副本。每版都在 frontend/uniapp 下执行 `npm test`、`npm run build:h5`。用以下命令核对页面、资源和测试版本。

```sh
find src tests -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum | sha256sum
```

旧版 SHA-256 为 `beb59c1f5e298aeae6b4e2ad316130086187ea053869274fdddc20018117e3ae`，11 个测试文件通过，H5 构建通过。

Playwright 驱动 Chromium 148.0.7778.96，视口依次为 320 × 568、375 × 812、390 × 844，中文界面，Asia/Shanghai。环境缺中文字体，为两版加载相同的 Noto Sans SC。浏览器从本地静态产物读取页面，接口由 Playwright 在本地模拟，无需真实账号或 AI 服务。固定数据为随包的冬瓜海带汤、番茄炒蛋和清炒小白菜，三道菜各两人份，一人做饭，双灶。正式会话从计划第 11 分钟开始检查，4 步已完成，炖汤和洗菜同时运行。

## 检查方法

- 对比文档宽度和视口宽度，检查页面内文本、按钮、表单及布局容器的左右边缘。逐个将可见按钮、输入框、选择项和计数器滚至可操作位置，用 elementFromPoint 核对中心点命中对象。浮层关闭后再检查普通页面。
- 从欢迎页进入两菜一汤，展开食材清单勾选一项，开始真实跟做并长按完成第一步，检查暂停和恢复。
- 用模拟账号打开已选三菜的做饭页，修改份量并生成计划。在双任务会话里延长炖汤 1 分钟，逐一完成洗菜和炖汤，检查两个任务各自的状态。
- 检查推荐结果、厨房人数调整与保存请求、空文本导入报错、文字导入跳转、编辑菜名保存以及示例人数从 2 减到 1 再加回 2。

## 改版验收结果

最终冻结版 SHA-256 为 `4753a6ec95c2b2f847982480151ef5f7f987f80c66e8e1d7af310380d1560240`。12 个测试文件通过，H5 与微信小程序构建通过。微信构建检查通过 12 个路由、11 个组件及 15 张打包图片的核对。登录页 WXML 含「看看两菜一汤怎么做」，时间线含「开始体验」、快速演示和真实计时，体验页有真实时间与 24 倍速标志。

- 两版每个尺寸各检查 12 个页面、食材展开和推荐结果，共 14 种页面状态。均未发现文档横向滚动、被测元素超出左右边界、滚动后控件中心被其他元素遮盖或末项压在固定栏下。新版各宽度滚到底时末项最小净空分别为 11、18、20 像素。单独测量示例最后一整行与底栏之间还有约 18、35、38 像素。
- 375 宽下，正式页暂停按钮顶边从纵坐标 1201 移到 56，两个加时按钮高度从 33 增到 44 像素。三个宽度均能在首屏看到双任务的长按、暂停、加时及提前结束。三种宽度下，正式页与游客页被测的长按、暂停、加时和提前结束按钮均至少 44 像素高。
- 三个宽度分别走完模拟登录、搜索无结果、按鸡蛋筛选、选择三道菜、生成计划、开始烹饪、完成第一步、暂停和恢复。另从未登录首页开始快速演示，保留进度并返回，再进入时仍暂停。
- 推荐两道菜后条件自动收起，重新展开把人数改到 3 再收起，两行菜仍保留。统一份量和单菜份量可分别调整。编辑器校验空菜名和空步骤，错误可见，修正后保存请求包含新菜名。厨房人数加 1 后，保存请求的做饭人数为 2。
- 未验证微信开发者工具和真机、原生 App、键盘弹出和异形屏安全区、真实云端同步、网络故障、实际烹饪及提醒送达。接口使用固定响应，重排检查覆盖前端状态与请求，不验证求解结果。

## 两项缺陷复验

第一版指纹为 `41da58dfec8448b948d3084e1c1a05fd16e41a8ef1dd56c42eaa30c7ccef3cb1`。最终冻结版已通过以下回归，截图均使用修复后的页面。

| 缺陷 | 复现与修复结果 |
|---|---|
| UI-01 | 320 宽下主长按按钮第一版高 40 像素。修复后游客和正式页均为 44 像素。脚本按各个按钮的实际矩形高度判定。 |
| UI-02 | 令洗菜计划开始于第 660 秒，炖汤开始于第 665 秒。第 670 秒恢复时，两项均未开始，计时排第二。第一版收起列表时没有「开始并计时」。修复后[无需展开即可启动炖汤](new-375-queue.png)，三个宽度均实测启动后炖汤、洗菜同时进行。 |

## 页面截图

下表为 375 × 812 的首屏，另保留小屏和大屏烹饪页作为对照。

| 页面 | 原版 | 改版 |
|---|---|---|
| 欢迎和登录 | [原版](old-375-login.png) | [改版](new-375-login.png) |
| 菜谱 | [原版](old-375-recipes.png) | [改版](new-375-recipes.png) |
| 搭配推荐 | [原版](old-375-discover.png) | [改版](new-375-discover.png) |
| 推荐结果 | [原版](old-375-recommended.png) | [改版](new-375-recommended.png) |
| 导入 | [原版](old-375-import.png) | [改版](new-375-import.png) |
| 编辑审核 | [原版](old-375-editor.png) | [改版](new-375-editor.png) |
| 做饭计划 | [原版](old-375-plan.png) | [改版](new-375-plan.png) |
| 厨房 | [原版](old-375-kitchen.png) | [改版](new-375-kitchen.png) |
| 确认示例 | [原版](old-375-sample.png) | [改版](new-375-sample.png) |
| 时间线 | [原版](old-375-timeline.png) | [改版](new-375-timeline.png) |
| 食材展开 | [原版](old-375-ingredients.png) | [改版](new-375-ingredients.png) |
| 游客跟做 | [原版](old-375-guest.png) | [改版](new-375-guest.png) |
| 正式烹饪 | [原版](old-375-execute.png) | [改版](new-375-execute.png) |
| 我的 | [原版](old-375-mine.png) | [改版](new-375-mine.png) |
| 游客跟做 · 320 | [原版](old-320-guest.png) | [改版](new-320-guest.png) |
| 正式烹饪 · 320 | [原版](old-320-execute.png) | [改版](new-320-execute.png) |
| 游客跟做 · 390 | [原版](old-390-guest.png) | [改版](new-390-guest.png) |
| 正式烹饪 · 390 | [原版](old-390-execute.png) | [改版](new-390-execute.png) |

另见改版做饭计划的 [320 宽](new-320-plan.png) 与 [390 宽](new-390-plan.png) 固定栏截图。

## 复现

从仓库根目录运行。需要 Node.js 22、npm、Chromium 运行依赖和可写临时目录。下列步骤在临时目录安装测试依赖，不修改应用依赖。浏览器脚本会拦截全部请求并读取本地构建产物，无需启动服务器。若已有可用 Chromium，可以设置 `CHROMIUM_PATH` 并跳过安装浏览器。

```sh
work=$(mktemp -d)
npm install --prefix "$work" --no-save playwright@1.64.0-alpha-1790635538000 @fontsource/noto-sans-sc@6.0.0
"$work/node_modules/.bin/playwright" install chromium
export NODE_PATH="$work/node_modules"
export QA_OUTPUT="$work/shots"
export QA_METRICS="$work/metrics"
export UNI_ROOT="$PWD/frontend/uniapp"
(cd "$UNI_ROOT" && npm ci && npm test && npm run build:h5 && npm run build:mp-weixin)
node docs/ui-redesign/qa/check.cjs new pages
node docs/ui-redesign/qa/check.cjs new journey
node docs/ui-redesign/qa/check.cjs new controls
```

复跑旧版可继续执行以下命令。旧版无需微信构建。两版都可将 `UNI_ROOT` 指向已构建的独立快照，跳过安装和构建步骤。截图默认写到脚本同目录，以上命令显式指定临时输出以保留本次结果。

```sh
mkdir -p "$work/old"
git archive c0d3913 frontend/uniapp | tar -x -C "$work/old"
export UNI_ROOT="$work/old/frontend/uniapp"
(cd "$UNI_ROOT" && npm ci && npm test && npm run build:h5)
node docs/ui-redesign/qa/check.cjs old pages
```

[验收脚本](check.cjs)的 pages 模式记录每个视口的误差和控件矩形，journey 模式检查改版连续操作，controls 模式单测折叠队列。前两项通过时每个尺寸的输出均以空错误列表 `[]` 结束，最后一项输出 `ready timer started from collapsed queue`。
