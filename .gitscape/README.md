# 维护个人主页

[刷新工作流](../.github/workflows/refresh-profile.yml) 在 [profile.toml](./profile.toml)、[icons/](./icons/) 或 [art/](./art/) 变更合入 `main` 后，更新根目录 README 的两条 GitScape 标记之间的内容和 `assets/`。每天北京时间 05:00 也会刷新，只有内容变化时才提交。

| 想改什么 | 编辑位置 |
| --- | --- |
| 封面与能力介绍 | 编辑 [README](../README.md) 中 `<!-- gitscape:start -->` 之前的内容。深浅色山景来自 [art/](./art/)，在系统减少动态效果时换用同配色的静态图 |
| 通用导航、打字签名和页脚 | 编辑 `<!-- gitscape:end -->` 之后的内容。全部仓库与开发笔记使用普通文字链接，签名继续使用 [assets/](../assets/) 中的深浅色与减弱动画版本 |
| 提交和 PR 摘要 | 每次刷新使用与开发统计相同的近 365 天数据，自动生成文字摘要并放在开发统计标题与图表之间；技术栈仍在统计之前 |
| 排列组件或技术卡片 | `components` 和 `skills`，按数组顺序展示 |
| 置顶项目 | `pinned_projects`，最多 6 个仓库名，其余位置自动补齐 |
| 自动生成的作品组件（启用时） | `project_layout = "showcase"` 简化标题行。改成 `"detailed"` 可恢复置顶标记、日期和语言 |
| 试用和文档链接 | 在 `[profiles.os233.project_links]` 下为仓库设置 `label` 和 HTTPS 地址 `url`。只在该仓库入选时显示 |
| 项目别名与中文简介 | `[profiles.os233.names]` 和 `[profiles.os233.captions]`，仓库名包含点号时用引号包起来 |
| 新增项目图标 | 把 SVG 放入 `icons/仓库名.svg`，再将仓库名加入 `project_icons`。大小写须与仓库一致，避免和技术卡片同名 |

工作流使用仓库所有者作为登录名。配置里的 `user` 供本地预览使用。公开配置中请勿填写令牌。刷新时会覆盖两条标记之间的手动编辑。请将能力介绍、技术栈与统计保留在折叠区外。

如需调整山景，编辑 `art/horizon-light.svg` 和 `art/horizon-dark.svg`。在主页仓库根目录运行 `python .gitscape/build_covers.py`，再用 `python .gitscape/build_covers.py --check` 确认静态回退不含动画且未与原图偏离。

## 本地预览

在 [GitScape](https://github.com/os233/GitScape) 根目录运行以下命令，假设两个仓库位于同一父目录。

```sh
python -m gitscape --config ../os233/.gitscape/profile.toml --live
python -m gitscape --config ../os233/.gitscape/profile.toml --offline
```

第一条更新公开数据，第二条复用本地快照。打开命令输出的 `preview.html` 查看 GitScape 生成的组件。封面、能力介绍、通用导航、提交摘要和页脚请在主页仓库的 README 查看。与线上统计对比时请使用相同的认证模式，详情见 [GitScape 使用教程](https://github.com/os233/GitScape#config)。

## 自动升级和回退

主页默认跟进 [GitScape 的 stable 分支](https://github.com/os233/GitScape/tree/stable)。GitScape 的 `main` 推送通过检查后才会更新该分支。主页在下次定时刷新、配置更新或手动运行时采用新版，无需修改工作流里的版本号。

1. **查看版本**　在 [Actions](https://github.com/os233/os233/actions/workflows/refresh-profile.yml) 打开一次刷新记录，运行摘要里的 GitScape 链接指向本次提交。离线检查和发布使用同一个 SHA。
2. **立即更新**　选择 **Refresh profile dashboard → Run workflow**，在 `main` 上运行。GitScape 发布本身不会触发主页仓库。
3. **临时回退**　在主页仓库的 **Settings → Secrets and variables → Actions → Variables** 新建仓库变量 `GITSCAPE_REF`，填写上次成功的 40 位 GitScape 提交号，再手动刷新。
4. **恢复自动升级**　删除 `GITSCAPE_REF` 后重新运行。若需恢复个人资料，在新提交中还原相应的 TOML 和图标。

工作流无法检出指定版本、校验未通过或生成失败时，现有主页会保留。配置文件和图标仍由本仓库维护。
