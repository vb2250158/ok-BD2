# 行为树任务

本文定义 ok-script 内置行为树任务框架。它是框架层能力，不属于某个具体项目的专用流程。

## 参考与取舍

设计参考了 Unity 生态中的成熟行为树编辑器，例如：

```text
<local-unity-project>/Assets/Behavior Designer/Documentation.pdf
```

参考它的目标不是兼容它，而是吸收一些成熟概念：

- 图形化树编辑区 + 节点属性面板
- 明确的节点运行状态
- 组合节点、控制节点、条件节点、动作节点的分类
- 节点显示名和备注
- 可禁用节点，方便局部调试
- 运行时状态日志和节点高亮
- 黑板变量，用于节点之间共享数据
- 外部树引用，作为后续复用能力
- 条件中断，作为后续响应式能力

第一版要保持小而稳定。核心目标是模板驱动的 UI 自动化，不实现 Unity 式组件绑定、属性映射或场景对象引用。

## 目标

ok-script 支持用 JSON 编写行为树任务。`ok_tasks/trees` 下的每个 JSON 文件会被加载成一个可运行任务；默认显示在现有 Tasks 页面，也可以通过 JSON 配置隐藏。

框架负责：

- 行为树 JSON 加载和校验
- 任务注册和刷新
- 行为树执行
- 内置节点、条件和动作注册表
- 内置 PySide 行为树编辑页
- 运行时节点状态事件，用于编辑器高亮

项目负责：

- 自己的行为树 JSON 文件
- 自己的模板素材
- 可选的项目自定义 detector/action
- 项目专属报告或领域文档

## 默认目录

```text
ok_tasks/
  trees/
    my_task.json
  assets/
    coco_annotations.json
```

`ok_tasks/trees` 是默认行为树任务目录。

第一版只扫描该目录下的 `*.json`。非法 JSON 不能阻塞其它合法行为树任务加载。

## 快速上手

1. 准备模板素材。

   继续使用 ok-script 原有 Templates/COCO 流程维护模板名。行为树节点只引用已有模板，不负责截图标注。

2. 创建行为树文件。

   可以复制 `docs/examples/behavior_tree_task.json` 到 `ok_tasks/trees/my_task.json`，也可以在 GUI 的 `Behavior Trees` 页面点击新建。

3. 修改任务信息和根节点。

   至少保留这些顶层字段：

   ```json
   {
     "schemaVersion": 1,
     "uid": "my-tree",
     "name": "我的行为树任务",
     "root": {
       "uid": "root",
       "type": "sequence",
       "name": "根节点",
       "children": []
     }
   }
   ```

4. 用节点表达流程。

   常见结构是外层 `repeat_until`，内部放一个 `selector`：

   - 先判断当前界面或模板是否可见
   - 匹配后执行点击、拖拽、等待或截图
   - 都不匹配时保留一个诊断截图节点，方便回看失败画面

5. 刷新并运行。

   保存 JSON 后在 `Behavior Trees` 页面点击刷新。合法行为树会出现在行为树编辑页；`visibleInTaskList` 未设为 `false` 的行为树也会出现在普通 Tasks 页面。运行时节点会按 `running`、`success`、`failure`、`error`、`skipped` 高亮。

6. 项目专属逻辑放到扩展注册表。

   通用 JSON 不直接 import 任意 Python 函数。需要项目自己的识别或动作时，在 OK 配置的 `behavior_tree.registry` 中注册 condition/action，然后在 JSON 里用注册名引用。

## JSON 结构

```json
{
  "schemaVersion": 1,
  "uid": "tree_auto_uid",
  "name": "任务显示名",
  "description": "任务说明",
  "root": {
    "uid": "node_auto_uid",
    "type": "selector",
    "name": "根节点",
    "children": []
  }
}
```

顶层必填字段：

- `schemaVersion`
- `uid`
- `name`
- `root`

顶层可选字段：

- `description`
- `enabled`
- `visibleInTaskList`
- `blackboard`
- `screens`
- `metadata`

节点字段：

- `uid`：稳定节点身份，由编辑器自动生成
- `type`：节点类型
- `name`：展示名
- `comment`：可选注释，只用于给维护者说明意图
- `enabled`：可选布尔值，默认 `true`
- `instant`：可选布尔值，默认 `true`
- `children`：组合节点或控制节点的子节点列表
- `params`：节点参数

`uid` 是内部稳定身份。用户可以改 `name`，但不应该手写或维护 `uid`。

禁用节点不执行。第一版中，禁用节点返回 `skipped`，用于临时跳过某段流程，并且不参与 selector/sequence 的成败判断。

`comment` 只是注释，不参与运行，不绑定任何组件，也不作为引用键。

`instant` 用于节流。`instant=true` 时，节点如果立刻返回 `success` 或 `failure`，执行器可以在同一个 tick 内继续执行后续节点。`instant=false` 时，执行器应在该节点结束后停住，下一个 tick 再继续。视觉自动化里连续点击经常需要隔一帧，这个字段用来表达这种需求。

## 节点状态

运行时节点状态：

- `idle`
- `running`
- `success`
- `failure`
- `error`
- `skipped`

`running`、`success`、`failure` 参与行为树决策。`skipped` 表示节点被禁用，不参与 selector/sequence 的成败判断；`idle` 和 `error` 主要用于编辑器显示和诊断。

## 第一版节点类型

### `selector`

按顺序执行子节点，直到某个子节点成功。

结果：

- 任一子节点成功：返回 `success`
- 所有子节点失败：返回 `failure`
- 禁用子节点返回 `skipped`，selector 会继续看后续子节点
- 全部子节点都被禁用：返回 `skipped`
- 任一子节点运行中：返回 `running`

### `sequence`

按顺序执行子节点，直到某个子节点失败。

结果：

- 所有子节点成功：返回 `success`
- 任一子节点失败：返回 `failure`
- 禁用子节点返回 `skipped`，sequence 会跳过该节点继续执行
- 全部子节点都被禁用：返回 `skipped`
- 任一子节点运行中：返回 `running`

### `condition`

调用注册表中的条件函数。

示例：

```json
{
  "uid": "node_auto_uid",
  "type": "condition",
  "name": "开始按钮可见",
  "params": {
    "condition": "template_visible",
    "template": "StartGame",
    "threshold": 0.72
  }
}
```

### `action`

调用注册表中的动作函数。

示例：

```json
{
  "uid": "node_auto_uid",
  "type": "action",
  "name": "点击开始游戏",
  "params": {
    "action": "click_template",
    "template": "StartGame",
    "threshold": 0.72,
    "after_sleep": 1.0
  }
}
```

### `repeat_until`

重复执行一个子节点，直到子节点返回指定状态，或达到最大循环次数/超时时间。

参数：

- `until`：目标状态，默认 `success`
- `max_times`：最大执行次数，默认 `1`
- `timeout_seconds`：可选总超时时间
- `interval`：每次失败后的等待秒数

### `retry`

重复执行一个子节点，直到子节点成功，或达到 `times`。

### `timeout`

在时间限制内执行一个子节点。

第一版的 `timeout` 是协作式语义：runner 会在同一任务线程里重复 tick 子节点直到成功或超时。它不会强制打断一个正在阻塞的 Python action；内置 action 应尽量使用 ok-script 的 `sleep`/等待能力，并保持可被任务禁用检查中断。

### `wait`

等待指定时长。

### `screenshot`

截取并记录当前画面，用于诊断。

### `subtree`

执行另一个行为树 JSON。子树通过文件路径引用，不通过树 UID 引用；UID 只用于节点身份。

路径可以写相对 `ok_tasks/trees` 的路径，编辑器会优先保存相对路径：

```json
{
  "uid": "node_auto_uid",
  "type": "subtree",
  "name": "执行领取奖励子树",
  "params": {
    "tree_path": "claim_rewards.json"
  }
}
```

每个 `subtree` 节点的 `enabled` 字段就是父行为树中的子树开关。父行为树显示在 Tasks 页面时，任务卡配置会把这些 `subtree` 节点列成折叠配置项：

- 开启：父行为树运行到对应 `subtree` 节点时会执行该子树。
- 关闭：父行为树 JSON 中对应 `subtree` 节点写入 `"enabled": false`，运行时该节点返回 `skipped`，子树不会执行。

如果某个行为树只用于调试或只作为子树复用，可以在该行为树 JSON 顶层写入 `"visibleInTaskList": false`。它会从普通 Tasks 页面隐藏，但仍会被加载，也仍可被其它行为树的 `subtree` 节点引用。

## 黑板变量

行为树执行器拥有一份任务级黑板字典。黑板是条件节点和动作节点之间共享数据的通道。

顶层 JSON 可以定义初始值：

```json
{
  "blackboard": {
    "lastMatchedTemplate": null,
    "lastScreenshotName": ""
  }
}
```

第一版要求：

- 任务启动时创建黑板
- 把顶层 `blackboard` 默认值复制到运行时黑板
- 允许内置条件和动作读写黑板
- 有必要时在运行时事件里暴露黑板变化，方便调试

第一版不需要完整黑板变量编辑器。节点属性面板可以先用原始 JSON 编辑黑板默认值。

## 不做 Unity 组件绑定

Behavior Designer 文档里的 Shared Variable、Variable Mapping、Scene Object Reference 主要服务 Unity 组件和场景对象。

ok-script 的行为树框架不直接绑定 Unity 组件，也不把节点参数映射到场景对象或 MonoBehaviour 属性。

ok-script 的对应设计是：

- 用模板名引用 UI 目标
- 用注册表引用 detector/action
- 用黑板在节点之间传递运行时数据
- 用项目扩展函数处理项目专属状态

如果以后某个项目确实需要接 Unity MCP 或其它运行时对象，也应该通过项目扩展 detector/action 适配，不进入通用行为树 JSON 的基础语义。

## 后续节点概念

这些概念不阻塞第一版，但 schema 不应让它们以后难以加入：

- `reference`：执行另一个行为树 JSON，可选传入黑板参数
- 条件中断：当条件变化时中断当前低优先级分支
- 事件条件/动作：发送和接收命名事件
- 观察变量：把黑板变量固定显示在节点旁边
- 优先级/效用 selector：按评分选择子节点，而不是固定顺序

条件中断适合响应式自动化。未来可能在组合节点参数中加入：

```json
{
  "params": {
    "abort": "none"
  }
}
```

可能值：

- `none`
- `self`
- `lower_priority`
- `both`

第一版不实现这些中断模式，除非核心执行器和编辑页已经稳定。

## 内置注册项

第一版聚焦模板驱动自动化。

内置条件：

- `template_visible`
- `screen_matches`
- `current_screen_is`

内置动作：

- `click_template`
- `relative_click`
- `drag_relative`
- `drag_template_to_relative`
- `detect_screen`
- `wait`
- `screenshot`

注册表必须允许项目按名称注册额外 detector/action。JSON 只能引用注册表中已有的名称，不能任意 import Python 函数路径。

同名注册默认会失败，避免项目扩展静默覆盖内置动作。确实需要替换时必须显式传 `replace=True`。

项目侧扩展入口：

```python
from ok.task.behavior_tree import default_behavior_tree_registry


def is_custom_state_visible(context, params):
    return True


def click_custom_target(context, params):
    context.task.click_relative(0.5, 0.5)
    return True


default_behavior_tree_registry.register_condition("custom_state_visible", is_custom_state_visible)
default_behavior_tree_registry.register_action("click_custom_target", click_custom_target)
```

也可以在 OK 配置里声明注册函数，框架启动时自动导入：

```python
config = {
    "behavior_tree": {
        "registry": [
            ["my_project.behavior_tree_ext", "register_behavior_tree"]
        ]
    }
}
```

注册函数签名：

```python
def register_behavior_tree(registry):
    registry.register_action("my_action", my_action)
    registry.register_condition("my_condition", my_condition)
```

示例行为树文件见 `docs/examples/behavior_tree_task.json`。它不会被框架自动加载；需要复制到 `ok_tasks/trees` 后才会作为任务出现。

## 模板目标

模板目标来自现有 Templates 流程和 COCO 标注文件。

行为树编辑页只选择已有模板名，不复制模板标注工具。

第一版预期行为：

- 模板选项从现有 COCO categories 读取
- `template_visible` 对当前截图执行模板匹配
- `click_template` 通过正常 task input 链路点击模板中心

## 界面识别

行为树可以在顶层声明 `screens`，把“当前是什么界面”表达成模板组合：

```json
{
  "screens": {
    "Home": {
      "all": ["HomeMenu"],
      "any": ["StartGame", "ContinueGame"],
      "none": ["Loading"]
    },
    "Bag": ["BagTitle"]
  }
}
```

含义：

- `all`：全部模板都可见才匹配
- `any`：至少一个模板可见才匹配
- `none`：这些模板都不可见才匹配
- 简写数组等价于 `{"all": [...]}`。

内置界面识别节点：

- `screen_matches`：判断指定界面是否匹配，成功时写入黑板 `current_screen`
- `current_screen_is`：判断当前界面；默认会重新检测，也可以传 `"detect": false` 只读黑板
- `detect_screen`：动作节点，按 `screens` 顺序识别当前界面，并写入 task info 的 `Current Screen`

示例：

```json
{
  "type": "action",
  "name": "识别当前界面",
  "params": {
    "action": "detect_screen"
  }
}
```

## 拖拽和点击

点击节点：

- `relative_click`：按屏幕相对坐标点击
- `click_template`：找到模板后点击模板框内位置

拖拽节点：

- `drag_relative`：从一个屏幕相对坐标拖到另一个屏幕相对坐标
- `drag_template_to_relative`：从模板框内位置拖到屏幕相对坐标

示例：

```json
{
  "type": "action",
  "name": "向上拖拽列表",
  "params": {
    "action": "drag_relative",
    "from_x": 0.5,
    "from_y": 0.82,
    "to_x": 0.5,
    "to_y": 0.25,
    "duration": 0.5,
    "after_sleep": 0.5
  }
}
```

## 运行模型

每个行为树 JSON 文件对应一个 `BehaviorTreeTask`。

执行流程：

```text
Task.run
  加载当前行为树文档
  创建 runner context
  tick 根节点
  发出节点状态事件
  更新 task info
  按需保存截图
```

运行时事件应包含：

- 任务 UID
- 节点 UID
- 节点类型
- 节点状态
- 消息
- 可选截图名和最近截图预览
- 可选动作/条件结果
- 可选黑板变化

编辑页使用这些事件高亮运行中的节点。

执行器还应支持任务状态日志。每次节点状态变化都记录任务 UID、节点 UID、节点类型、状态和消息。这个日志同时服务实时高亮和执行后报告。

## 可视化编辑

行为树页使用 PySide 原生节点画布展示行为树结构：

- 左侧是行为树 JSON 文件列表
- 中间是节点图画布，节点之间用连线表示父子关系
- 节点图画布支持拖动平移，滚轮缩放，并会在加载/重建后自动适配内容
- 右侧是选中节点的属性 JSON、模板选择、截图预览
- 点击节点图中的节点会选中对应节点并加载右侧属性
- 新增、复制、删除、上移、下移节点后，节点图会立即重建
- 运行时节点会按状态高亮：running、success、failure、error、skipped

第一版保留右侧 JSON 属性编辑，避免过早把动态参数做成大量硬编码表单；但主要结构浏览和运行反馈应通过节点图完成。

## 任务加载和刷新

`TaskManager` 启动时扫描 `ok_tasks/trees`。

刷新流程：

1. 卸载之前由 JSON 加载的行为树任务
2. 重新扫描 `ok_tasks/trees/*.json`
3. 将合法文件加载为 `BehaviorTreeTask`
4. 保留 Python 任务不变
5. 发送 `task_list_updated`

非法行为树文件应记录为加载错误，并显示在行为树编辑页。

## 内置编辑页

编辑页是现有应用里的 PySide 页面。

第一版必需操作：

- 新建行为树 JSON
- 复制行为树 JSON
- 删除行为树 JSON
- 保存行为树 JSON
- 刷新行为树任务
- 运行选中的行为树任务
- 新增节点
- 删除节点
- 复制节点
- 上移/下移节点
- 修改节点类型
- 修改节点名称
- 修改节点注释
- 修改节点参数
- 显示运行时节点状态
- 显示最新截图名或预览

模板编辑入口仍然是现有 Templates 页面。

## 错误处理

加载错误：

- JSON 格式错误
- 缺少顶层必填字段
- 缺少根节点
- 节点 UID 重复
- 不支持的节点类型

运行错误：

- 未知 condition/action 名称
- 缺少必填参数
- 模板目标不存在
- 点击目标未找到
- 必需子节点缺失
- 超时或重试耗尽

错误应显示在 task info 和行为树编辑页。

## 示例

```json
{
  "schemaVersion": 1,
  "uid": "tree_enter_game",
  "name": "进入游戏",
  "description": "关闭阻塞弹窗，进入游戏，并在空闲 UI 可见时停止。",
  "root": {
    "uid": "root_selector",
    "type": "repeat_until",
    "name": "运行到空闲状态",
    "params": {
      "until": "success",
      "max_times": 40,
      "interval": 1
    },
    "children": [
      {
        "uid": "main_selector",
        "type": "selector",
        "name": "选择当前可见动作",
        "children": [
          {
            "uid": "close_popup_sequence",
            "type": "sequence",
            "name": "关闭弹窗",
            "children": [
              {
                "uid": "close_popup_visible",
                "type": "condition",
                "name": "关闭按钮可见",
                "params": {
                  "condition": "template_visible",
                  "template": "ClosePopup"
                }
              },
              {
                "uid": "click_close_popup",
                "type": "action",
                "name": "点击关闭按钮",
                "params": {
                  "action": "click_template",
                  "template": "ClosePopup",
                  "after_sleep": 1.0
                }
              }
            ]
          },
          {
            "uid": "start_game_sequence",
            "type": "sequence",
            "name": "开始游戏",
            "children": [
              {
                "uid": "start_game_visible",
                "type": "condition",
                "name": "开始游戏可见",
                "params": {
                  "condition": "template_visible",
                  "template": "StartGame"
                }
              },
              {
                "uid": "click_start_game",
                "type": "action",
                "name": "点击开始游戏",
                "params": {
                  "action": "click_template",
                  "template": "StartGame",
                  "after_sleep": 2.0
                }
              }
            ]
          },
          {
            "uid": "idle_visible",
            "type": "condition",
            "name": "空闲界面可见",
            "params": {
              "condition": "template_visible",
              "template": "IdleMenu"
            }
          },
          {
            "uid": "advance_dialogue",
            "type": "action",
            "name": "推进对话",
            "params": {
              "action": "relative_click",
              "x": 0.5,
              "y": 0.7,
              "after_sleep": 1.0
            }
          }
        ]
      }
    ]
  }
}
```

## 测试清单

Loader：

- 空 `ok_tasks/trees` 可以正常加载
- 一个合法 JSON 生成一个任务
- 多个合法 JSON 生成多个任务
- 非法 JSON 不阻塞合法 JSON
- 删除 JSON 后刷新，任务从列表移除

Runner：

- `selector` 在第一个匹配子节点成功时成功
- `sequence` 在任一子节点失败时失败
- `repeat_until` 在子节点返回目标状态时停止
- `retry` 遵守 `times`
- `timeout` 在配置时限后失败
- `template_visible` 使用现有模板匹配
- `click_template` 走正常 task click 链路
- `screenshot` 记录截图名并在编辑页显示最近截图预览

Editor：

- 新建、复制、删除、保存、刷新行为树文件
- 新增、复制、删除、移动节点
- 生成的节点 UID 保持唯一且稳定
- 模板参数选项来自现有 COCO categories
- 运行任务时能高亮节点状态更新
